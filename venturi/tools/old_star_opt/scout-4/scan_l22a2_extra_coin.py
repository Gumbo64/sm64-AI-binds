import os, sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p53 = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-1/v053_opt.m64")

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)

for i in range(96391): g.step_game(p53[i])
print(f"L22A2 entry f=96391: L{sj.level}A{sj.area} c={sj.coins} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})")

# Track EVERY active object in gObjectPool (240 slots) during p53[96391:96988] that comes within 400u of Mario and is coin-like (oInteractType & 0x10 = INTERACT_COIN!)
min_d = {}
collected = set()
prev_c = sj.coins
for i in range(96391, 96988):
    g.step_game(p53[i])
    mp = sj.pos
    if sj.coins > prev_c:
        print(f"  f={i} (+{i-96391:3d}): COLLECTED coin -> c={sj.coins} pos=({mp[0]:.1f},{mp[1]:.1f},{mp[2]:.1f}) act=0x{sj.action:x}")
    prev_c = sj.coins
    if sj.level == 22 and sj.area == 2:
        pool = sj.base + jp_core.JP["gObjectPool"]
        for slot in range(240):
            ob = pool + slot * 0x260
            active = ctypes.c_int16.from_address(ob + 0x74).value
            if not (active & 1): continue
            itype = ctypes.c_uint32.from_address(ob + 0x130).value
            if itype == 0x10:  # INTERACT_COIN
                ox = ctypes.c_float.from_address(ob + 0xa0).value
                oy = ctypes.c_float.from_address(ob + 0xa4).value
                oz = ctypes.c_float.from_address(ob + 0xa8).value
                d = math.dist(mp, (ox, oy, oz))
                if slot not in min_d or d < min_d[slot][0]:
                    min_d[slot] = (d, i, (ox, oy, oz), sj.coins)

print("\nClosest UNCOLLECTED (still active at end or min_d > 0) INTERACT_COIN objects in L22A2:")
for slot, (d, f, pos, c_at) in sorted(min_d.items(), key=lambda kv: kv[1][0])[:20]:
    print(f"  slot={slot:3d} min_d={d:6.1f} at f={f} (+{f-96391:3d}, c={c_at}) coin_pos=({pos[0]:.1f},{pos[1]:.1f},{pos[2]:.1f})")
