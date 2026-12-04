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
for i in range(94526): g.step_game(p53[i])
r0 = ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value # 0xd48e
for i in range(94526, JP_L22A1): g.step_game(p53[i])
st_a1 = jp_gen.copy(g)
nom_rng = ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value

# Build LFSR sequence from r0 (0..120), where nom_rng is at index 62!
seq = []
c = r0
for k in range(130):
    seq.append(c)
    c = sm64_rng(c)
nom_pos = seq.index(nom_rng)
print(f"nom_rng={nom_rng:#06x} at seq[{nom_pos}], punch_3f(0x0ecb) at seq[{seq.index(0x0ecb) if 0x0ecb in seq else -1}]")

# Check rel = -62..+60 (seq[0..122]) for c495>=29, c642>=37, mri2==3, OR coins>=92!!
print("=== SCAN rel = -62..+60 FROM nom_rng ===")
for idx in range(0, min(len(seq), nom_pos + 60)):
    s = seq[idx]; rel = idx - nom_pos
    jp_gen.copy_to(st_a1, g); sj.refresh_base()
    ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = s
    c495 = 0; c642 = 0; mri2 = 0
    for r in range(496): g.step_game(base_l22[r])
    c495 = sj.coins
    if c495 < 29: continue
    for r in range(496, 643): g.step_game(base_l22[r])
    c642 = sj.coins
    if c642 < 37: continue
    for r in range(643, 1360):
        g.step_game(base_l22[r])
        if r == 978:
            o28 = sj.base + jp_core.JP["gObjectPool"] + 28 * 0x260
            mri2 = ctypes.c_int32.from_address(o28 + 0x14c).value
    print(f"  rel={rel:+3d} (seq[{idx:3d}] rng={s:#06x}): c495={c495} c642={c642} mri2={mri2} final=L{sj.level}A{sj.area} c={sj.coins}")
