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

# Run to r=496 and print r=496..579
for i in range(JP_L22A1 + 496):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
st496 = jp_gen.copy(g)
print(f"r=496: c={sj.coins} act=0x{sj.action:x} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.1f} rng=0x{get_rng():04x}")

for r in range(496, 580):
    g.step_game(base_l22[r])
    p = base_l22[r]
    if r in (496, 500, 505, 510, 515, 520, 525, 530, 535, 540, 545, 550, 555, 560, 565, 570, 575, 578) or (p.button & 0x8000):
        print(f"  r={r}: btn=0x{p.button:04x} s=({p.stick_x:4d},{p.stick_y:4d}) c={sj.coins} act=0x{sj.action:8x} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.1f} rng=0x{get_rng():04x}")

# Target at r=578 (after stepping r=578, i.e., end of 578)
jp_gen.copy_to(st496, g); sj.refresh_base()
for r in range(496, 579): g.step_game(base_l22[r])
t_pos = sj.pos; t_yaw = sj.yaw; t_fv = sj.fvel; t_act = sj.action; t_c = sj.coins; t_rng = get_rng(); t_lak = get_lak()
print(f"\nTarget JP[578]: c={t_c} act=0x{t_act:x} pos={t_pos} yaw={t_yaw} fv={t_fv:.4f} lak={t_lak} rng=0x{t_rng:04x}")

# Also test: if we ONLY perturb A-button (toggle A on 1-3 frames in 496..570) and check which give DIFFERENT rng@578 AND small dp@578!
cands = []
# Try toggling A on single frames, shifting existing A-presses, or small stick pulses!
def test_mod(name, mods):
    jp_gen.copy_to(st496, g); sj.refresh_base()
    for r in range(496, 579):
        p = base_l22[r]
        if r in mods: p = GamePad(*mods[r])
        g.step_game(p)
    dp = math.dist(sj.pos, t_pos)
    dy = abs(s16diff(sj.yaw, t_yaw))
    dfv = abs(sj.fvel - t_fv)
    rng = get_rng()
    if rng != t_rng and sj.coins >= t_c and dp < 400:
        # Also test what happens if we inject rng into exact t_state! (quick oracle!)
        cands.append((dp, rng, sj.action == t_act, sj.coins, name, mods))

# Scan A toggles on 496..572
for r0 in range(496, 572):
    p = base_l22[r0]
    test_mod(f"togA_{r0}", {r0: (p.button ^ 0x8000, p.stick_x, p.stick_y)})
    if r0 + 1 < 572:
        p1 = base_l22[r0+1]
        test_mod(f"togA2_{r0}", {r0: (p.button ^ 0x8000, p.stick_x, p.stick_y), r0+1: (p1.button ^ 0x8000, p1.stick_x, p1.stick_y)})

# Save exact state at JP[578] to oracle-test which rng@578 gives c642=37 AND mri2@978=3!
jp_gen.copy_to(st496, g); sj.refresh_base()
for r in range(496, 579): g.step_game(base_l22[r])
st578 = jp_gen.copy(g)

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

uniq_rngs = {}
for item in sorted(cands, key=lambda x: x[0]):
    dp, rng, same_act, c, name, mods = item
    if rng not in uniq_rngs:
        uniq_rngs[rng] = item

print(f"\nFound {len(cands)} candidates ({len(uniq_rngs)} unique rng@578) with dp<400!")
winners = []
for rng, (dp, _, same_act, c, name, mods) in sorted(uniq_rngs.items(), key=lambda kv: kv[1][0]):
    c642, mri2, c1090, c1359, lv, ar = oracle_578(rng)
    if c642 >= 37 and mri2 == 3:
        winners.append((dp, rng, same_act, c, name, c642, mri2, c1090, c1359, lv, ar))
        print(f"  WINNER! {name:14s} dp={dp:6.1f} same_act={same_act} c={c} rng=0x{rng:04x} -> c642={c642} mri2={mri2} c1090={c1090} c1359={c1359} L{lv}A{ar}")
print(f"Total winners (c642>=37 & mri2==3): {len(winners)}")
