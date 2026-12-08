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
for i in range(JP_L22A1 + 495):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
st495 = jp_gen.copy(g)

# 1. Check: how sensitive is c642 (5-coin box) and c1095 (Mr.I #2 Blue Coin!) to gRandomSeed16 at r=495 (AFTER Mr.I #1 is already collected!)?
print("=== RNG SENSITIVITY AFTER r=495 (20 random seeds) ===")
c37_cnt = 0; c92_cnt = 0
for s in range(0, 65536, 3277):
    jp_gen.copy_to(st495, g); sj.refresh_base()
    ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = s
    c642 = 0; c1095 = 0
    for r in range(495, 1360):
        g.step_game(base_l22[r])
        if r == 642: c642 = sj.coins
        if r == 1095: c1095 = sj.coins
    if c642 >= 37: c37_cnt += 1
    if sj.coins >= 92: c92_cnt += 1
    if c642 >= 37 or sj.coins >= 91:
        print(f"  seed={s:#06x}: c642={c642} c1095={c1095} final_L{sj.level}A{sj.area} c={sj.coins}")
print(f"Summary (20 seeds @ r=495): c642>=37: {c37_cnt}/20, final>=92: {c92_cnt}/20")

# 2. Check ALL places where Mario can collect +1..+5 coins AFTER r=1136 (e.g. knocking obj[64] or obj[63] small bully into lava, or r=1280..1359!)
jp_gen.copy_to(st495, g); sj.refresh_base()
for r in range(495, 1150): g.step_game(base_l22[r])
st1150 = jp_gen.copy(g)
# Print obj[64] (small bully near 6813,307,1622) & Mario at r=1155..1170!
print("\n=== MARIO vs obj[64] SMALL BULLY AT r=1155..1170 ===")
for r in range(1150, 1172):
    g.step_game(base_l22[r])
    if r >= 1155:
        o64 = sj.base + jp_core.JP["gObjectPool"] + 64 * 0x260
        bx = ctypes.c_float.from_address(o64+0xa0).value; by = ctypes.c_float.from_address(o64+0xa4).value; bz = ctypes.c_float.from_address(o64+0xa8).value
        bact = ctypes.c_int32.from_address(o64+0x14c).value
        d = math.hypot(sj.pos[0]-bx, sj.pos[2]-bz)
        print(f"  r={r}: Mario=({sj.pos[0]:6.1f},{sj.pos[1]:5.1f},{sj.pos[2]:6.1f}) bully64=({bx:6.1f},{by:5.1f},{bz:6.1f}) act={bact} d={d:5.1f}")
