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

def s16diff(a, b):
    d = (a - b) & 0xffff
    return d - 65536 if d >= 32768 else d

base_l22 = []
for r in range(1360):
    if 264 <= r <= 382: base_l22.append(GamePad(*lk["pads"][r - 264]))
    elif 685 <= r <= 708: base_l22.append(GamePad(*pab["pads_b"][r - 685]))
    else: base_l22.append(pus[US_L22A1 + r])

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)

# === PART 1: Find shortest L6A3 sequence hitting rng_a1 = 0x1665 (rel = +11 -> 87c at +0f in L22A1!) ===
for i in range(94526): g.step_game(p53[i])
st94526 = jp_gen.copy(g)
star_sel_pads = p53[94614:94659]

# Notice: walking in L6A3 advances RNG by +1/frame; dust/skid advances by +4; punching advances by 0!
# Let's try walking gently sideways/back-and-forth for k=1..14 frames, then diving into painting!
best_hub11 = None
py_rng = random.Random(11)
walk_moves = [
    GamePad(0, -33, 70), GamePad(0, -65, 0), GamePad(0, 65, 0), GamePad(0, 0, -65),
    GamePad(0, 0, 65), GamePad(0, -25, 51), GamePad(0, 25, 51), GamePad(0, 0, 0),
    GamePad(0x2000, -86, 126), GamePad(0x4000, 0, 0), GamePad(0, -127, 0), GamePad(0, 127, 0),
]
seen_r = {}
for trial in range(1200):
    L = py_rng.randint(1, 14)
    pre = [py_rng.choice(walk_moves) for _ in range(L)]
    jp_gen.copy_to(st94526, g); sj.refresh_base()
    used = []
    for p in pre:
        g.step_game(p); used.append(p)
        if sj.action == 0x1300 or sj.level == 22: break
    for k in range(25):
        if sj.action == 0x1300 or sj.level == 22: break
        # Steer straight north toward painting (-1375, -3974) using Z+B dive once moving north!
        if k < 11: p = p53[94526 + k]
        else: p = GamePad(0x6000 if (k == 12) else 0, -40, 120)
        g.step_game(p); used.append(p)
    if sj.action != 0x1300 and sj.level != 22: continue
    for _ in range(90):
        if sj.level == 22 and sj.area == 2: break
        g.step_game(GamePad(0, 0, 0)); used.append(GamePad(0, 0, 0))
    if sj.level != 22 or sj.area != 2: continue
    for p in star_sel_pads:
        g.step_game(p); used.append(p)
        if sj.level == 22 and sj.area == 1: break
    if sj.level != 22 or sj.area != 1: continue
    g.step_game(GamePad(0, 0, 0)); used.append(GamePad(0, 0, 0))
    extra = (94526 + len(used)) - JP_L22A1
    if extra > 14: continue
    ra1 = ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value
    if ra1 not in seen_r or extra < seen_r[ra1][0]:
        seen_r[ra1] = (extra, [(p.button, p.stick_x, p.stick_y) for p in used])
    if ra1 == 0x1665 and (best_hub11 is None or extra < best_hub11[0]):
        best_hub11 = (extra, [(p.button, p.stick_x, p.stick_y) for p in used])

print(f"L6A3 search found {len(seen_r)} unique rng_a1! Hit 0x1665 (rel=+11)? {best_hub11[0] if best_hub11 else None}")
if best_hub11:
    json.dump({"extra": best_hub11[0], "start_f": 94526, "rng_a1": 0x1665, "pads": best_hub11[1]},
              open(f"{ROOT}/tools/old_star_opt/scout-4/v053_hub_rel11.json", "w"))

# === PART 2: On rng_a1 = 0x1665 (87c at +0f!!), test killing Mr.I #2 (-0x100/f spin!) in r=930..985 (+0f lock JP[985]!) ===
g2 = jp_gen.create_game(); sj2 = jp_core.FastState(g2, jp_core.JP)
for i in range(JP_L22A1): g2.step_game(p53[i])
ctypes.c_uint16.from_address(sj2.base + jp_core.JP["gRandomSeed16"]).value = 0x1665
for r in range(930): g2.step_game(base_l22[r])
st930_11 = jp_gen.copy(g2)
c929 = sj2.coins
for r in range(930, 986): g2.step_game(base_l22[r])
t_pos = sj2.pos; t_yaw = sj2.yaw; t_fv = sj2.fvel; t_act = sj2.action; t_c = sj2.coins
t_lak = ctypes.c_int16.from_address(sj2.base + jp_core.JP["gLakituState"] + 0x5c).value
print(f"\nOn rel=+11: r=929 c={c929}, Target JP[985]: c={t_c} pos={tuple(round(v,2) for v in t_pos)} yaw={t_yaw} fv={t_fv:.3f}")

# Trace Mr.I #2 yaw & Mario angle on r=930..975 on rel=+11 so we see exact gaze crossing!
jp_gen.copy_to(st930_11, g2); sj2.refresh_base()
for r in range(930, 976):
    g2.step_game(base_l22[r])
    if r % 5 == 0 or r in (932, 938, 945, 950, 973):
        o28 = sj2.base + jp_core.JP["gObjectPool"] + 28 * 0x260
        my = ctypes.c_int32.from_address(o28 + 0xd4).value
        ma = ctypes.c_int32.from_address(o28 + 0x14c).value
        ang = int(math.atan2(sj2.pos[0] - 6673, sj2.pos[2] + 3060) * 32768 / math.pi)
        d = math.hypot(sj2.pos[0] - 6673, sj2.pos[2] + 3060)
        print(f"  r={r}: d={d:5.1f} ang={ang:6d} mri2_yaw={my:6d} act={ma}")
