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

seq = []
seen = {}
r = 0
while r not in seen:
    seen[r] = len(seq)
    seq.append(r)
    r = lfsr_next(r)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)

def get_rng():
    return ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value
def set_rng(v):
    ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = v
def get_obj_act(idx):
    return ctypes.c_int32.from_address(sj.base + jp_core.JP["gObjectPool"] + idx * 0x260 + 0x14c).value

for i in range(94520):
    g.step_game(p53[i])
st_94520 = jp_gen.copy(g)
print(f"At f=94520: L{sj.level}A{sj.area} rng=0x{get_rng():04x} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) act=0x{sj.action:x}")

print("p53[94520:94542]:")
for f in range(94520, 94542):
    r_prev = get_rng()
    g.step_game(p53[f])
    dr = (seen[get_rng()] - seen[r_prev]) % len(seq)
    if dr > 30000: dr -= len(seq)
    p = p53[f]
    print(f"  f={f}: pad=({p.button},{p.stick_x},{p.stick_y}) L{sj.level}A{sj.area} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) act=0x{sj.action:x} rng=0x{get_rng():04x} (dLFSR={dr:+d})")

for f in range(94542, JP_L22A1):
    g.step_game(p53[f])
st_entry = jp_gen.copy(g)
rng0 = get_rng()
idx0 = seen[rng0]
print(f"\nBase L22A1 entry f={JP_L22A1}: L{sj.level}A{sj.area} rng0=0x{rng0:04x} idx0={idx0}")

# Check LFSR offsets -20 .. +120 on base_l22!
print("\n=== TEST 1: LFSR offsets -20..+120 on base_l22 (checking c495, c642, mri2@978, c1090, c1359) ===")
good = []
for off in range(-20, 121):
    rr = seq[(idx0 + off) % len(seq)]
    jp_gen.copy_to(st_entry, g); sj.refresh_base()
    set_rng(rr)
    c495 = c642 = c1090 = 0
    mri2 = -1
    for t in range(1360):
        g.step_game(base_l22[t])
        if t == 495: c495 = sj.coins
        elif t == 642: c642 = sj.coins
        elif t == 978: mri2 = get_obj_act(28)
        elif t == 1090: c1090 = sj.coins
    c1359 = sj.coins
    if c1359 >= 87 or c642 >= 37:
        good.append((off, rr, c495, c642, mri2, c1090, c1359, sj.level, sj.area))
        print(f"  off={off:+3d} rng=0x{rr:04x}: c495={c495} c642={c642} mri2@978={mri2} c1090={c1090} c1359={c1359} L{sj.level}A{sj.area}")
print(f"Found {len(good)} offsets with c1359>=87 or c642>=37")
