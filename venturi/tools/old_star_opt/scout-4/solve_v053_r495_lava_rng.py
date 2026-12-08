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

def sm64_rng(s):
    if s == 0x560a: s = 0
    s0 = (s & 0xff) << 8; s0 = (s0 ^ s) & 0xffff
    s = ((s0 & 0xff) << 8) | ((s0 & 0xff00) >> 8)
    s0 = ((s0 & 0xff) << 1) ^ s; s1 = (s0 >> 1) ^ 0xff80
    if (s0 & 1) == 0: s = 0 if s1 == 0xaa55 else (s1 ^ 0x1ff4)
    else: s = s1 ^ 0x8180
    return s & 0xffff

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
r495_nom = ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value
print(f"Nominal rng@495 = {r495_nom:#06x}, c495 = {sj.coins}")

# 1. Check LFSR +0..+250 at r=495 (takes ~3 seconds!)
t0 = time.time()
cur = r495_nom
w92 = []; w91 = []; w87_mri2 = []
for step in range(250):
    jp_gen.copy_to(st495, g); sj.refresh_base()
    ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = cur
    for r in range(495, 643): g.step_game(base_l22[r])
    c642 = sj.coins
    if c642 >= 37:
        mri2 = 0
        for r in range(643, 1360):
            g.step_game(base_l22[r])
            if r == 978:
                o28 = sj.base + jp_core.JP["gObjectPool"] + 28 * 0x260
                mri2 = ctypes.c_int32.from_address(o28 + 0x14c).value
        if sj.level == 22 and sj.area == 2:
            if sj.coins >= 92:
                print(f"  *** JACKPOT @495 LFSR +{step:3d} (rng={cur:#06x}): COINS={sj.coins}!! ***")
                w92.append((step, cur, sj.coins))
            elif mri2 == 3:
                w87_mri2.append((step, cur, sj.coins))
    cur = sm64_rng(cur)
print(f"Scanned 250 LFSR steps @495 in {time.time()-t0:.1f}s: >=92c={len(w92)} ({w92}), 87c+mri2_dead={len(w87_mri2)} (first 8: {w87_mri2[:8]})")

# 2. Also check what happens when we toggle A / vary stick on r=496..620 — how many unique rng@632 AND how many LFSR steps!
# Check Mario's ground/lava frames in r=495..632!
jp_gen.copy_to(st495, g); sj.refresh_base()
prev_rng = r495_nom
print("\n=== FRAMES IN r=495..632 WHERE gRandomSeed16 ADVANCES BY >= 4 STEPS ===")
for r in range(495, 633):
    g.step_game(base_l22[r])
    nr = ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value
    # count steps from prev_rng to nr (up to 30)
    tmp = prev_rng; cnt = 0
    while tmp != nr and cnt < 30:
        tmp = sm64_rng(tmp); cnt += 1
    if cnt >= 4 or (sj.action & 0xfff) == 0x446:
        if cnt >= 4:
            print(f"  r={r:3d}: +{cnt:2d} RNG steps  act={sj.action:#x} y={sj.pos[1]:5.1f} c={sj.coins}")
    prev_rng = nr
