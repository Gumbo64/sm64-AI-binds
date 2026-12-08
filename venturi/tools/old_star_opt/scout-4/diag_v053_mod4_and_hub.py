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
    if (s0 & 1) == 0:
        r = 0 if s1 == 0xaa55 else (s1 ^ 0x1ff4)
    else:
        r = s1 ^ 0x8180
    return r & 0xffff

seq = []; seen = {}; r = 0
while r not in seen:
    seen[r] = len(seq); seq.append(r); r = lfsr_next(r)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)

def get_rng(): return ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value
def set_rng(v): ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = v
def get_obj_act(idx): return ctypes.c_int32.from_address(sj.base + jp_core.JP["gObjectPool"] + idx * 0x260 + 0x14c).value

for i in range(94526): g.step_game(p53[i])
st_94526 = jp_gen.copy(g)
for i in range(94526, JP_L22A1): g.step_game(p53[i])
st_entry = jp_gen.copy(g)
rng0 = get_rng(); idx0 = seen[rng0]

# 1) Check ALL multiples of 4 in -16..+600 on base_l22!
print("=== TEST 1: Multiples of 4 in off=-16..+600 ===")
for off in range(-16, 601, 4):
    rr = seq[(idx0 + off) % len(seq)]
    jp_gen.copy_to(st_entry, g); sj.refresh_base()
    set_rng(rr)
    c642 = c1090 = 0; mri2 = -1
    for t in range(1360):
        g.step_game(base_l22[t])
        if t == 642: c642 = sj.coins
        elif t == 978: mri2 = get_obj_act(28)
        elif t == 1090: c1090 = sj.coins
    if sj.coins >= 87 or (c642 >= 37 and mri2 == 3):
        print(f"  off={off:+4d} (walk={((off+16)//4):3d}) rng=0x{rr:04x}: c642={c642} mri2@978={mri2} c1090={c1090} c1359={sj.coins} L{sj.level}A{sj.area}")

# 2) Check L6A3 non-mod-4 RNG generators! (jump-land, GP, backflip, longjump, dive-rollout, wall-bonk)
print("\n=== TEST 2: L6A3 dLFSR from st_94526 for diverse moves (up to 20f) ===")
moves = {
    "jump_land": [(0x8000,0,0)] + [(0,0,0)]*22,
    "jump_gp": [(0x8000,0,0)] + [(0,0,0)]*3 + [(0x2000,0,0)]*2 + [(0,0,0)]*18,
    "walk1_dive": [(0,-33,70)] + [(0x4000,-33,70)] + [(0,0,0)]*15,
    "walk2_dive": [(0,-33,70)]*2 + [(0x4000,-33,70)] + [(0,0,0)]*15,
    "crouch_bf": [(0x2000,0,0)] + [(0xA000,0,0)] + [(0,0,0)]*25,
    "punch_3": [(0x4000,0,0)] + [(0,0,0)]*4 + [(0x4000,0,0)] + [(0,0,0)]*4 + [(0x4000,0,0)] + [(0,0,0)]*10,
    "walk_skid": [(0,-33,70)]*4 + [(0,33,-70)]*6 + [(0,0,0)]*6,
    "dive_wall": [(0,-33,70)] + [(0x4000,127,0)]*12,
    "lj_back": [(0,0,-127)]*3 + [(0xA000,0,-127)] + [(0,0,0)]*15,
}
for name, seq_p in moves.items():
    jp_gen.copy_to(st_94526, g); sj.refresh_base()
    r0 = get_rng()
    drs = []
    for k, pad in enumerate(seq_p):
        r_a = get_rng()
        g.step_game(GamePad(*pad))
        r_b = get_rng()
        dr = (seen[r_b] - seen[r_a]) % len(seq)
        if dr != 0: drs.append((k, dr))
    tot = (seen[get_rng()] - seen[r0]) % len(seq)
    print(f"  {name:12s}: tot={tot:3d} (mod4={tot%4}) steps={drs[:10]}")
