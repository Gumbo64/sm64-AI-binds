import os, sys, math, ctypes, json
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p53 = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-1/v053_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)
lk = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_lock_r382_e0.json"))
JP_L22A1 = 94659; US_L22A1 = 66235; S1_L22A2 = 96391; S1_EXIT = 96988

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
for r in range(1360): g.step_game(jp_l22[r])
st_a2 = jp_gen.copy(g)

# Dump ALL coin objects & formations in L22A2 and trace S1's 597f path!
g.step_game(p53[S1_L22A2])
pool = sj.base + jp_core.JP["gObjectPool"]
a2_objs = {}
for i in range(240):
    o = pool + i * 0x260
    if not ctypes.c_uint16.from_address(o + 0x74).value: continue
    bhv = ctypes.c_uint32.from_address(o + 0x20c).value
    it = ctypes.c_uint32.from_address(o + 0x130).value
    ox = ctypes.c_float.from_address(o + 0xa0).value
    oy = ctypes.c_float.from_address(o + 0xa4).value
    oz = ctypes.c_float.from_address(o + 0xa8).value
    bp = ctypes.c_uint32.from_address(o + 0x144).value
    if (it & 0x10) or bhv in (0x007f5350, 0x007f5380, 0x007f8a90, 0x007f7e20, 0x007f6c10):
        a2_objs[i] = (bhv, it, bp, (round(ox), round(oy), round(oz)))

jp_gen.copy_to(st_a2, g); sj.refresh_base()
ctypes.c_int16.from_address(sj.base + jp_core.JP["gMarioStates"] + 0xa8).value = 92
a2_path = []
all_coins_seen = {}
for k, p in enumerate(p53[S1_L22A2:S1_EXIT]):
    g.step_game(p)
    a2_path.append((k, sj.pos, sj.coins))
    pool = sj.base + jp_core.JP["gObjectPool"]
    for i in range(240):
        o = pool + i * 0x260
        if not ctypes.c_uint16.from_address(o + 0x74).value: continue
        if not (ctypes.c_uint32.from_address(o + 0x130).value & 0x10): continue
        ox = ctypes.c_float.from_address(o + 0xa0).value
        oy = ctypes.c_float.from_address(o + 0xa4).value
        oz = ctypes.c_float.from_address(o + 0xa8).value
        key = (round(ox), round(oy), round(oz))
        d3 = math.sqrt((ox-sj.pos[0])**2 + (oy-sj.pos[1])**2 + (oz-sj.pos[2])**2)
        if key not in all_coins_seen or d3 < all_coins_seen[key][0]:
            all_coins_seen[key] = (round(d3,1), k, i, sj.coins)

print(f"=== L22A2 COIN SPAWNERS ({len(a2_objs)}) ===")
for i, (bhv, it, bp, pos) in sorted(a2_objs.items()):
    print(f"  obj[{i:3d}] bhv={bhv:#010x} it={it:#x} bp={bp:#010x} pos={pos}")

print(f"\n=== ALL L22A2 COINS SEEN ({len(all_coins_seen)}), sorted by min 3D dist to S1 path ===")
for pos, (d3, k, i, c) in sorted(all_coins_seen.items(), key=lambda kv: kv[1][0]):
    # Check if collected (was Mario within 140u?)
    print(f"  d3={d3:6.1f} @k={k:3d} pos={pos} (c_at_k={c})")
