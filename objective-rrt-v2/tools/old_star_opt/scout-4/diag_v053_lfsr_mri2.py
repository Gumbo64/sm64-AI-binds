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
for i in range(JP_L22A1): g.step_game(p53[i])
st_a1 = jp_gen.copy(g)
nom_rng = ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value

# Check LFSR -4..+60 from nom_rng! (compute backward 4 steps by finding predecessors or stepping from f=94526's rng 0xd48e!)
g2 = jp_gen.create_game(); sj2 = jp_core.FastState(g2, jp_core.JP)
for i in range(94526): g2.step_game(p53[i])
r0 = ctypes.c_uint16.from_address(sj2.base + jp_core.JP["gRandomSeed16"]).value # 0xd48e
# Find where nom_rng is relative to r0 (step forward from r0)
seq = []
c = r0
nom_pos = None
for k in range(200):
    seq.append(c)
    if c == nom_rng: nom_pos = k
    c = sm64_rng(c)
print(f"r0(94526)={r0:#06x}, nom_rng(94659)={nom_rng:#06x} is at +{nom_pos} steps from r0!")

# Check every step from nom_pos-10 to nom_pos+80!
for idx in range(max(0, nom_pos - 10), min(len(seq), nom_pos + 80)):
    s = seq[idx]
    rel = idx - nom_pos
    jp_gen.copy_to(st_a1, g); sj.refresh_base()
    ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = s
    c495 = 0; c642 = 0; mri2_978 = 0; bc1092 = None; d_bc = 9999.0
    for r in range(1360):
        g.step_game(base_l22[r])
        if r == 495: c495 = sj.coins
        if r == 642: c642 = sj.coins
        if r == 978:
            o28 = sj.base + jp_core.JP["gObjectPool"] + 28 * 0x260
            mri2_978 = ctypes.c_int32.from_address(o28 + 0x14c).value
        if r == 1092 and mri2_978 == 3:
            pool = sj.base + jp_core.JP["gObjectPool"]
            for i in range(240):
                bo = pool + i * 0x260
                if not ctypes.c_uint16.from_address(bo + 0x74).value: continue
                if not (ctypes.c_uint32.from_address(bo + 0x130).value & 0x10): continue
                ox = ctypes.c_float.from_address(bo + 0xa0).value
                oy = ctypes.c_float.from_address(bo + 0xa4).value
                oz = ctypes.c_float.from_address(bo + 0xa8).value
                if abs(ox - 6673) < 600 and abs(oz + 3060) < 600:
                    bc1092 = (round(ox,1), round(oy,1), round(oz,1))
                    d_bc = math.sqrt((ox-sj.pos[0])**2 + (oy-sj.pos[1]-80)**2 + (oz-sj.pos[2])**2)
    if c495 >= 29 and c642 >= 37:
        print(f"  rel={rel:+3d} (rng={s:#06x}): final={sj.coins} c495={c495} c642={c642} mri2={mri2_978} bc1092={bc1092} d_bc={d_bc:.0f}")
