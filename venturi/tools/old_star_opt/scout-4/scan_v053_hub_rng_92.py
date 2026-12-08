import os, sys, math, ctypes, json
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p53 = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-1/v053_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)
lk = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_lock_r382_mri1_red2.json"))
pab = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_patch_a2b.json"))
JP_V052 = 94371; JP_L22A1 = 94659; US_L22A1 = 66235

base_l22 = []
for r in range(1360):
    if 264 <= r <= 382: base_l22.append(GamePad(*lk["pads"][r - 264]))
    elif 685 <= r <= 708: base_l22.append(GamePad(*pab["pads_b"][r - 685]))
    else: base_l22.append(pus[US_L22A1 + r])

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_V052): g.step_game(p53[i])
st_v052 = jp_gen.copy(g)
for i in range(JP_V052, JP_L22A1): g.step_game(p53[i])
st_a1 = jp_gen.copy(g)

# 1. Test 250 seeds at L22A1 entry to see hit rate of >= 92 coins at +0f!
print("=== TEST 250 SEEDS AT L22A1 ENTRY ON +0f base_l22 ===")
hits_92 = []; hits_91 = []
for k in range(250):
    s = (k * 263 + 17) & 0xffff
    jp_gen.copy_to(st_a1, g); sj.refresh_base()
    ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = s
    for r in range(1360): g.step_game(base_l22[r])
    if sj.level == 22 and sj.area == 2:
        if sj.coins >= 92: hits_92.append((sj.coins, s))
        elif sj.coins >= 91: hits_91.append((sj.coins, s))
print(f"250 seeds: >=92c: {len(hits_92)} ({hits_92[:8]}), ==91c: {len(hits_91)}")

# 2. Directly scan 1-frame stick nudges in L6A3 hub entry (f=94371..94605) for EXACT 94659 L22A1 entry + >=92 coins at +0f!!
print("\n=== SCAN L6A3 HUB ENTRY (f=94371..94605) FOR 100% LEGAL +0f >=92c VOLCANO ENTRY ===")
seen_rng = set()
legal_92 = []
legal_91 = []
for f_mod in range(JP_V052, 94605):
    o = p53[f_mod]
    for dsx, dsy in [(1,0),(-1,0),(0,1),(0,-1),(2,0),(-2,0),(0,2),(0,-2)]:
        nx = max(-128, min(127, o.stick_x + dsx)); ny = max(-128, min(127, o.stick_y + dsy))
        if nx == o.stick_x and ny == o.stick_y: continue
        jp_gen.copy_to(st_v052, g); sj.refresh_base()
        ok_a1 = False
        for f in range(JP_V052, JP_L22A1):
            p = GamePad(o.button, nx, ny) if f == f_mod else p53[f]
            g.step_game(p)
        if sj.level == 22 and sj.area == 1:
            # Check RNG at L22A1 entry (also check Mario pos == nominal!)
            rng_a1 = ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value
            if rng_a1 in seen_rng: continue
            seen_rng.add(rng_a1)
            for r in range(1360): g.step_game(base_l22[r])
            if sj.level == 22 and sj.area == 2:
                if sj.coins >= 92:
                    print(f"  *** LEGAL +0f >=92c JACKPOT!! coins={sj.coins} f_mod={f_mod} d=({dsx:+d},{dsy:+d}) rng_a1={rng_a1:#06x} ***")
                    legal_92.append((sj.coins, f_mod, dsx, dsy, rng_a1))
                elif sj.coins == 91:
                    legal_91.append((sj.coins, f_mod, dsx, dsy, rng_a1))
        if len(legal_92) >= 5: break
    if len(legal_92) >= 5: break
print(f"Unique L22A1 entry RNGs tested: {len(seen_rng)} | legal >=92c: {len(legal_92)} | legal 91c: {len(legal_91)}")
if legal_92:
    json.dump({"legal_92": legal_92, "legal_91": legal_91[:10]},
              open(f"{ROOT}/tools/old_star_opt/scout-4/v053_legal_92_hub_nudge.json", "w"))
