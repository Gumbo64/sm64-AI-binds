import os, sys, math, ctypes, json, time, random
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
st94526 = jp_gen.copy(g)
r0 = ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value # 0xd48e

# 1. FIRST: Check EVERY LFSR step from 0 to 2500 from nom_rng (0xf4c4) on +0f base_l22!
# With 3-stage filter (r=495 -> r=642 -> r=1360), 2500 steps takes ONLY ~12 seconds!!
g2 = jp_gen.create_game(); sj2 = jp_core.FastState(g2, jp_core.JP)
for i in range(JP_L22A1): g2.step_game(p53[i])
st_a1 = jp_gen.copy(g2)
nom_rng = ctypes.c_uint16.from_address(sj2.base + jp_core.JP["gRandomSeed16"]).value

# Also check how many LFSR steps a Ground-Pound / Jump-Land / Skid in L6A3 advances from r0!
star_sel_pads = p53[94614:94659]
def test_hub_seq(name, pre):
    jp_gen.copy_to(st94526, g); sj.refresh_base()
    used = []
    for p in pre:
        g.step_game(p); used.append(p)
        if sj.action == 0x1300 or sj.level == 22: break
    for k in range(30):
        if sj.action == 0x1300 or sj.level == 22: break
        p = p53[94526 + k] if k < 11 else GamePad(0x4000 if (k % 6 == 0) else 0, -50, 127)
        g.step_game(p); used.append(p)
    if sj.action != 0x1300 and sj.level != 22:
        print(f"  [{name:14s}] failed to enter painting: pos={tuple(round(v,0) for v in sj.pos)} act={sj.action:#x}")
        return
    for _ in range(90):
        if sj.level == 22 and sj.area == 2: break
        g.step_game(GamePad(0, 0, 0)); used.append(GamePad(0, 0, 0))
    for p in star_sel_pads:
        g.step_game(p); used.append(p)
        if sj.level == 22 and sj.area == 1: break
    g.step_game(GamePad(0, 0, 0)); used.append(GamePad(0, 0, 0))
    extra = (94526 + len(used)) - JP_L22A1
    ra1 = ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value
    # find step offset from nom_rng
    c = nom_rng; off = -1
    for step in range(2000):
        if c == ra1: off = step; break
        c = sm64_rng(c)
    print(f"  [{name:14s}] extra={extra:+3d}f rng_a1={ra1:#06x} LFSR_offset=+{off}")

print("=== TEST L6A3 HIGH-RNG ACTIONS (GP / DIVE / JUMP / SKID / PUNCH) ===")
test_hub_seq("nominal", [])
test_hub_seq("jump_1f", [GamePad(0x8000, -40, 100)] + [GamePad(0, -40, 100)]*12)
test_hub_seq("gp_fast", [GamePad(0x8000, 0, 0), GamePad(0, 0, 0), GamePad(0x2000, 0, 0)] + [GamePad(0, 0, 0)]*14)
test_hub_seq("dive_roll", [GamePad(0x4000, -40, 100), GamePad(0, -40, 100), GamePad(0x8000, -40, 100)] + [GamePad(0, -40, 100)]*6)
test_hub_seq("skid_6f", [GamePad(0, 0, -128)]*6 + [GamePad(0, 0, 127)]*6)
test_hub_seq("punch_3f", [GamePad(0x4000, 0, 0), GamePad(0, 0, 0), GamePad(0, 0, 0)])
test_hub_seq("backflip", [GamePad(0x2000, 0, 0), GamePad(0xa000, 0, 0)] + [GamePad(0, 0, 127)]*14)

# 2. Scan LFSR steps +0..+1500 from nom_rng for >= 92c on +0f base_l22!!
print("\n=== SCAN LFSR +0..+1500 FROM nom_rng ON +0f base_l22 ===")
t0 = time.time()
cur = nom_rng; hits92 = []
for step in range(1500):
    jp_gen.copy_to(st_a1, g2); sj2.refresh_base()
    ctypes.c_uint16.from_address(sj2.base + jp_core.JP["gRandomSeed16"]).value = cur
    for r in range(496): g2.step_game(base_l22[r])
    if sj2.coins >= 29:
        for r in range(496, 643): g2.step_game(base_l22[r])
        if sj2.coins >= 37:
            for r in range(643, 1360): g2.step_game(base_l22[r])
            if sj2.level == 22 and sj2.area == 2 and sj2.coins >= 92:
                print(f"  *** JACKPOT!! LFSR +{step:4d} (rng={cur:#06x}): coins={sj2.coins}!! ***")
                hits92.append((step, cur, sj2.coins))
    cur = sm64_rng(cur)
print(f"Done 1500 LFSR steps in {time.time()-t0:.1f}s -> {len(hits92)} >=92c JACKPOTS: {hits92}")
