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
st_entry = jp_gen.copy(g)

# 1. Check Mr. I #1 (near (-3135, 307, 3470)) at r=336 & r=495, and Mr. I #2 (near (6674, 154, -3062)) at r=975 & r=1092!
# Also find ALL uncollected static coins within 400u of Mario's L22A1 trajectory (free +0..5f grabs!)
pool_off = jp_core.JP["gObjectPool"]
def find_mri_and_coins(base, mp, rmax=500):
    pool = base + pool_off
    out = []
    for i in range(240):
        o = pool + i * 0x260
        if not ctypes.c_uint16.from_address(o + 0x74).value: continue
        ox = ctypes.c_float.from_address(o + 0xa0).value
        oy = ctypes.c_float.from_address(o + 0xa4).value
        oz = ctypes.c_float.from_address(o + 0xa8).value
        d = math.sqrt((ox-mp[0])**2 + (oy-mp[1])**2 + (oz-mp[2])**2)
        if d < rmax:
            itype = ctypes.c_uint32.from_address(o + 0x130).value
            if itype & 0x10 or (abs(ox + 3135) < 200 and abs(oz - 3470) < 200) or (abs(ox - 6674) < 200 and abs(oz + 3062) < 200):
                bhv = ctypes.c_uint32.from_address(o + 0x20c).value
                act = ctypes.c_int32.from_address(o + 0x14c).value
                f100 = ctypes.c_int32.from_address(o + 0xf4).value # oMrIUnkF4 or similar
                out.append((round(d,1), i, f"it={itype:#x}", f"bhv={bhv:#x}", f"act={act}", (round(ox),round(oy),round(oz))))
    out.sort()
    return out

near_uncollected = {}
for r in range(1360):
    g.step_game(jp_l22[r])
    if r in (336, 488, 494, 695, 880, 973, 1085, 1092):
        print(f"\n=== r={r} pos={tuple(round(v,1) for v in sj.pos)} c={sj.coins} ===")
        for x in find_mri_and_coins(sj.base, sj.pos, 600)[:8]:
            print(" ", x)
    # Record any uncollected coin object Mario passes within 320u of!
    pool = sj.base + pool_off
    mp = sj.pos
    for i in range(240):
        o = pool + i * 0x260
        if not ctypes.c_uint16.from_address(o + 0x74).value: continue
        if (ctypes.c_uint32.from_address(o + 0x130).value & 0x10) == 0: continue
        ox = ctypes.c_float.from_address(o + 0xa0).value
        oy = ctypes.c_float.from_address(o + 0xa4).value
        oz = ctypes.c_float.from_address(o + 0xa8).value
        d = math.sqrt((ox-mp[0])**2 + (oy-mp[1])**2 + (oz-mp[2])**2)
        if d < 320 and (i not in near_uncollected or d < near_uncollected[i][0]):
            near_uncollected[i] = (round(d,1), r, (round(ox),round(oy),round(oz)), f"{ctypes.c_uint32.from_address(o+0x20c).value:#x}")

# Check which of near_uncollected are STILL active at r=1358 (uncollected coins right next to our path!)
still_active = []
pool = sj.base + pool_off
for i, info in near_uncollected.items():
    o = pool + i * 0x260
    if ctypes.c_uint16.from_address(o + 0x74).value and (ctypes.c_uint32.from_address(o + 0x130).value & 0x10):
        still_active.append((info[1], info[0], i, info[2], info[3]))
still_active.sort()
print(f"\n=== UNCOLLECTED COINS WE PASSED WITHIN 320u OF ({len(still_active)}) ===")
for x in still_active[:25]:
    print(f"  r={x[0]:4d} d={x[1]:5.1f} obj[{x[2]:3d}] pos={x[3]} bhv={x[4]}")
