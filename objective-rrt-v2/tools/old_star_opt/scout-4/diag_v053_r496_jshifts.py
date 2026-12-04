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

def s16diff(a, b):
    d = (a - b) & 0xffff
    return d - 65536 if d >= 32768 else d

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)

def get_rng(): return ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value
def get_obj_act(idx): return ctypes.c_int32.from_address(sj.base + jp_core.JP["gObjectPool"] + idx * 0x260 + 0x14c).value
def get_lak(): return ctypes.c_int16.from_address(sj.base + jp_core.JP["gLakituState"] + 0x5c).value

for i in range(JP_L22A1 + 496):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
st496 = jp_gen.copy(g)
for r in range(496, 579): g.step_game(base_l22[r])
st578 = jp_gen.copy(g)
t_pos = sj.pos; t_yaw = sj.yaw; t_fv = sj.fvel; t_act = sj.action; t_c = sj.coins; t_rng = get_rng(); t_lak = get_lak()

# First: check how often random rng@578 gives c642>=37 AND mri2==3!
# And shift the 3 jumps at r=515, r=536..537, r=556!
def run_shifts(j1, j2, j3):
    # j1 replaces A at 515 (or None); j2 replaces A at 536..537 (1 or 2 frames); j3 replaces A at 556
    jp_gen.copy_to(st496, g); sj.refresh_base()
    for r in range(496, 579):
        p = base_l22[r]
        b = p.button & ~0x8000
        if r == j1: b |= 0x8000
        if r == j2 or r == j2 + 1: b |= 0x8000
        if r == j3: b |= 0x8000
        g.step_game(GamePad(b, p.stick_x, p.stick_y))
    return math.dist(sj.pos, t_pos), abs(s16diff(sj.yaw, t_yaw)), abs(sj.fvel - t_fv), sj.action == t_act, sj.coins, get_rng()

uniq = {}
for j1 in range(510, 518):
    for j2 in range(531, 541):
        for j3 in range(551, 561):
            dp, dy, dfv, sact, c, rng = run_shifts(j1, j2, j3)
            if rng == t_rng or c < t_c or not sact or dp > 250:
                continue
            if rng not in uniq or dp < uniq[rng][0]:
                uniq[rng] = (dp, dy, dfv, c, j1, j2, j3)

print(f"Found {len(uniq)} unique rng@578 with same_act, c>={t_c}, dp<=250!")

def oracle_578(rng_val):
    jp_gen.copy_to(st578, g); sj.refresh_base()
    ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = rng_val
    c642 = c1090 = 0; mri2 = -1
    for r in range(579, 1360):
        g.step_game(base_l22[r])
        if r == 642: c642 = sj.coins
        elif r == 978: mri2 = get_obj_act(28)
        elif r == 1090: c1090 = sj.coins
    return c642, mri2, c1090, sj.coins, sj.level, sj.area

winners = []
n_c37 = 0
for rng, (dp, dy, dfv, c, j1, j2, j3) in sorted(uniq.items(), key=lambda kv: kv[1][0]):
    c642, mri2, c1090, c1359, lv, ar = oracle_578(rng)
    if c642 >= 37: n_c37 += 1
    if c642 >= 37 and mri2 == 3:
        winners.append((dp, dy, dfv, c, j1, j2, j3, rng, c642, mri2, c1090, c1359, lv, ar))
        print(f"  WIN! j=({j1},{j2},{j3}) dp={dp:6.1f} dy={dy:4d} dfv={dfv:.2f} rng=0x{rng:04x} -> c642={c642} mri2={mri2} c1090={c1090} c1359={c1359} L{lv}A{ar}")
    elif c1359 >= 92:
        print(f"  JACKPOT 92c!! j=({j1},{j2},{j3}) dp={dp:6.1f} rng=0x{rng:04x} -> c642={c642} mri2={mri2} c1090={c1090} c1359={c1359} L{lv}A{ar}")
print(f"Summary: {n_c37}/{len(uniq)} had c642>=37; {len(winners)} had BOTH c642>=37 & mri2==3!")
