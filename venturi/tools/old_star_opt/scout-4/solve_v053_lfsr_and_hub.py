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
    s0 = (s & 0xff) << 8
    s0 = (s0 ^ s) & 0xffff
    s = ((s0 & 0xff) << 8) | ((s0 & 0xff00) >> 8)
    s0 = ((s0 & 0xff) << 1) ^ s
    s1 = (s0 >> 1) ^ 0xff80
    if (s0 & 1) == 0:
        if s1 == 0xaa55: s = 0
        else: s = s1 ^ 0x1ff4
    else:
        s = s1 ^ 0x8180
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
print(f"Nominal L22A1 entry (f=94659) rng={nom_rng:#06x}")

# 1. Check LFSR steps -20..+300 from nom_rng (takes ~2 seconds with 3-stage filter!)
t0 = time.time()
cur = nom_rng
win92 = []; win91 = []; win87 = []
for step in range(400):
    jp_gen.copy_to(st_a1, g); sj.refresh_base()
    ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = cur
    for r in range(496): g.step_game(base_l22[r])
    c495 = sj.coins
    if c495 >= 29:
        for r in range(496, 643): g.step_game(base_l22[r])
        c642 = sj.coins
        if c642 >= 36:
            for r in range(643, 1360): g.step_game(base_l22[r])
            if sj.level == 22 and sj.area == 2:
                if sj.coins >= 92:
                    print(f"  *** LFSR +{step:3d} (rng={cur:#06x}): COINS={sj.coins} (c495={c495}, c642={c642}) ***")
                    win92.append((step, cur, sj.coins))
                elif sj.coins == 91:
                    win91.append((step, cur, c642))
                elif sj.coins >= 87:
                    win87.append((step, cur, c642))
    cur = sm64_rng(cur)
print(f"Scanned 400 LFSR steps in {time.time()-t0:.1f}s: >=92c={len(win92)} ({win92[:6]}), 91c={len(win91)} ({win91[:6]}), 87c={len(win87)} ({win87[:6]})")

# 2. Now check how many LFSR steps from 0xd48e (f=94526) we can reach in L6A3 within extra <= +14f!
g2 = jp_gen.create_game(); sj2 = jp_core.FastState(g2, jp_core.JP)
for i in range(94526): g2.step_game(p53[i])
st94526 = jp_gen.copy(g2)
# Precompute LFSR index table from nom_rng (forward 0..400 and backward!)
lfsr_idx = {}
c = nom_rng
for k in range(500):
    lfsr_idx[c] = k
    c = sm64_rng(c)

star_sel_pads = p53[94614:94659] # L22A2 star select -> L22A1 (45f)
reached = {} # rng_a1 -> (extra, lfsr_step, pads)
rng_py = random.Random(7)
moves = [
    GamePad(0, -86, 126), GamePad(0, 86, -126), GamePad(0, 127, 0), GamePad(0, -128, 0),
    GamePad(0, 0, 127), GamePad(0, 0, -128), GamePad(0x2000, -86, 126), GamePad(0x4000, -86, 126),
    GamePad(0x8000, -86, 126), GamePad(0x2000, 0, 0), GamePad(0x4000, 0, 0), GamePad(0, 0, 0),
    GamePad(0x8000, 127, 0), GamePad(0x8000, -128, 0), GamePad(0x4000, 86, -126),
]

def run_hub(pre):
    jp_gen.copy_to(st94526, g2); sj2.refresh_base()
    used = []
    for p in pre:
        g2.step_game(p); used.append(p)
        if sj2.action == 0x1300 or sj2.level == 22: break
    # Now steer Mario straight toward painting (-1370, -3974) until act == 0x1300!
    for k in range(25):
        if sj2.action == 0x1300 or sj2.level == 22: break
        if k < 11: p = p53[94526 + k]
        else: p = GamePad(0x4000 if (k % 5 == 0) else 0, -60, 120)
        g2.step_game(p); used.append(p)
    if sj2.action != 0x1300 and sj2.level != 22: return
    # Wait out the 77-frame painting warp animation!
    for _ in range(90):
        if sj2.level == 22 and sj2.area == 2: break
        g2.step_game(GamePad(0, 0, 0)); used.append(GamePad(0, 0, 0))
    if sj2.level != 22 or sj2.area != 2: return
    # Star select!
    for p in star_sel_pads:
        g2.step_game(p); used.append(p)
        if sj2.level == 22 and sj2.area == 1: break
    if sj2.level != 22 or sj2.area != 1: return
    g2.step_game(GamePad(0, 0, 0)); used.append(GamePad(0, 0, 0))
    extra = (94526 + len(used)) - JP_L22A1
    if extra > 14: return
    r_a1 = ctypes.c_uint16.from_address(sj2.base + jp_core.JP["gRandomSeed16"]).value
    if r_a1 not in reached or extra < reached[r_a1][0]:
        reached[r_a1] = (extra, lfsr_idx.get(r_a1, -1), [(p.button, p.stick_x, p.stick_y) for p in used])

run_hub([])
for _ in range(800):
    L = rng_py.randint(1, 14)
    pre = [rng_py.choice(moves) for _ in range(L)]
    run_hub(pre)

steps_hit = sorted(set(v[1] for v in reached.values() if v[1] >= 0))
print(f"L6A3 (extra <= +14f) reached {len(reached)} unique rng_a1! LFSR steps hit: {steps_hit[:25]} (max={max(steps_hit) if steps_hit else -1})")
# Check if ANY reached rng_a1 is in win92!
w92_set = {x[1] for x in win92}
for r_a1, (extra, step, upads) in reached.items():
    if r_a1 in w92_set:
        print(f"  *** DIRECT HUB JACKPOT!! extra={extra:+d}f lfsr=+{step} rng={r_a1:#06x} ***")
        json.dump({"extra": extra, "step": step, "rng_a1": r_a1, "start_f": 94526, "hub_pads": upads},
                  open(f"{ROOT}/tools/old_star_opt/scout-4/v053_hub_jackpot_92.json", "w"))
