import os, sys, math, ctypes, json, time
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

# 1. Inspect what Mario does in L6A3 hub entry (f=94371..94659) & when gRandomSeed16 changes!
print("=== INSPECT L6A3 HUB ENTRY (94371..94659) ===")
prev_rng = ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value
rng_changes = []
for f in range(JP_V052, JP_L22A1 + 1):
    g.step_game(p53[f])
    rng = ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value
    if rng != prev_rng:
        rng_changes.append((f, f - JP_V052, f"{prev_rng:#06x}->{rng:#06x}", hex(sj.action), sj.level, sj.area))
        prev_rng = rng
print(f"Total RNG changes in L6A3->L22A1: {len(rng_changes)}")
for x in rng_changes[:15]: print(" ", x)
if len(rng_changes) > 15:
    print("  ...")
    for x in rng_changes[-5:]: print(" ", x)

# 2. Check which frames in L6A3 (94371..94614) change rng_a1 when we tweak stick (±10..±60) or press A/B/Z!
# Wait: also check if dust/footstep/skid in L22A1 r=0..263 (when Mario lands & grabs shell!) changes RNG!
# Actually, let's check BOTH L6A3 AND L22A1 r=264..382 (wait: r=264..382 ALREADY has our 119-frame patch)!
# Let's first test L6A3 stick tweaks (±5, ±15, ±30, ±50) + button A/Z/B taps on 1 frame in 94371..94605!
print("\n=== TEST GENERATING UNIQUE rng_a1 FROM L6A3 HUB (0..+2f entry tolerance) ===")
seen = {}
for f_mod in range(JP_V052, 94610, 2):
    o = p53[f_mod]
    # Try stick tweaks + Z/B/A toggle (note: keep entry <= 94661, i.e., <= +2f!)
    cands = []
    for dsx, dsy in [(15,0),(-15,0),(0,15),(0,-15),(40,0),(-40,0),(0,40),(0,-40)]:
        cands.append((o.button, max(-128,min(127,o.stick_x+dsx)), max(-128,min(127,o.stick_y+dsy))))
    for bmask in [0x2000, 0x4000, 0x8000]: # Z, B, A
        cands.append((o.button ^ bmask, o.stick_x, o.stick_y))
    for nb, nsx, nsy in cands:
        jp_gen.copy_to(st_v052, g); sj.refresh_base()
        a1_f = None
        for f in range(JP_V052, JP_L22A1 + 4):
            p = GamePad(nb, nsx, nsy) if f == f_mod else p53[f]
            g.step_game(p)
            if sj.level == 22 and sj.area == 1:
                a1_f = f + 1
                break
        if a1_f is not None and a1_f <= JP_L22A1 + 2:
            rng_a1 = ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value
            if rng_a1 not in seen:
                seen[rng_a1] = (a1_f - JP_L22A1, f_mod, nb, nsx, nsy, tuple(round(v,1) for v in sj.pos))
print(f"Found {len(seen)} unique rng_a1 from 1-frame L6A3 tweaks! Testing them with 3-stage filter...")

# Test all unique rng_a1!
best_list = []
for rng_a1, (df, f_mod, nb, nsx, nsy, _) in seen.items():
    jp_gen.copy_to(st_v052, g); sj.refresh_base()
    for f in range(JP_V052, JP_L22A1 + df):
        p = GamePad(nb, nsx, nsy) if f == f_mod else p53[f]
        g.step_game(p)
    # Fast filter: run to r=495
    for r in range(496): g.step_game(base_l22[r])
    c495 = sj.coins
    if c495 < 29: continue
    for r in range(496, 643): g.step_game(base_l22[r])
    c642 = sj.coins
    if c642 < 36: continue
    for r in range(643, 1360): g.step_game(base_l22[r])
    if sj.level == 22 and sj.area == 2:
        best_list.append((sj.coins, -df, c495, c642, f_mod, nb, nsx, nsy, rng_a1))
        if sj.coins >= 91:
            print(f"  HIT c={sj.coins} df={df:+d} c495={c495} c642={c642} f_mod={f_mod} rng={rng_a1:#06x}")
best_list.sort(reverse=True)
print(f"Top 10 from 1-frame L6A3 tweaks (out of {len(seen)} unique RNGs):")
for x in best_list[:10]: print(" ", x)
