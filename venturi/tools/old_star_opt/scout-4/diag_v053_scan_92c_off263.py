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

def lfsr_next(r):
    if r == 0x560a: r = 0
    s0 = ((r & 0xff) << 8) ^ r
    r = ((s0 & 0xff) << 8) | ((s0 & 0xff00) >> 8)
    s0 = ((s0 & 0xff) << 1) ^ r
    s1 = (s0 >> 1) ^ 0xff80
    if (s0 & 1) == 0: r = 0 if s1 == 0xaa55 else (s1 ^ 0x1ff4)
    else: r = s1 ^ 0x8180
    return r & 0xffff

seq = []; seen = {}; r = 0
while r not in seen:
    seen[r] = len(seq); seq.append(r); r = lfsr_next(r)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)

def get_rng(): return ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value
def set_rng(v): ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = v
def get_obj_act(idx): return ctypes.c_int32.from_address(sj.base + jp_core.JP["gObjectPool"] + idx * 0x260 + 0x14c).value

for i in range(JP_L22A1 + 264):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
    if i == JP_L22A1 + 188: rng189_0 = get_rng()
st263 = jp_gen.copy(g)
rng263_0 = get_rng(); idx263_0 = seen[rng263_0]
dlfsr_0 = (idx263_0 - seen[rng189_0]) % len(seq)
print(f"Base r=189->263 dlfsr_0 = {dlfsr_0} (mod4={dlfsr_0%4}), rng263_0 = 0x{rng263_0:04x}")

# Scan off263 in -400..+400 for DIRECT 92c jackpots!
jacks = []
for off in range(-400, 401):
    rr = seq[(idx263_0 + off) % len(seq)]
    jp_gen.copy_to(st263, g); sj.refresh_base()
    set_rng(rr)
    # Fast early prune: check c495>=29 or c642>=37!
    c495 = c642 = 0; mri2 = -1
    for r in range(264, 1360):
        g.step_game(base_l22[r])
        if r == 495: c495 = sj.coins
        elif r == 642:
            c642 = sj.coins
            if c642 < 37: break
        elif r == 978:
            mri2 = get_obj_act(28)
            if mri2 != 3: break
    if sj.coins >= 92 and sj.level == 22 and sj.area == 2:
        jacks.append((off, rr, c495, c642, mri2, sj.coins))
        print(f"  *** 92c JACKPOT!! off263={off:+4d} (mod4={off%4}) rng263=0x{rr:04x} c495={c495} c642={c642} mri2={mri2} c1359={sj.coins} ***")
print(f"Found {len(jacks)} DIRECT 92c JACKPOTS in off263 = -400..+400!")
