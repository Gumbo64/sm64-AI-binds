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
def set_rng(v): ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = v
def get_obj_act(idx): return ctypes.c_int32.from_address(sj.base + jp_core.JP["gObjectPool"] + idx * 0x260 + 0x14c).value
def get_lak(): return ctypes.c_int16.from_address(sj.base + jp_core.JP["gLakituState"] + 0x5c).value

# Build checkpoints along base_l22
for i in range(JP_L22A1 + 1086):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
    r = i - JP_L22A1
    if r == 495: st496 = jp_gen.copy(g)
    elif r == 578:
        st578 = jp_gen.copy(g)
        t578 = (sj.pos, sj.yaw, sj.fvel, sj.action, sj.coins, get_lak(), get_rng())
    elif r == 631:
        st631 = jp_gen.copy(g)
        t631 = (sj.pos, sj.yaw, sj.fvel, sj.action, sj.coins, get_lak(), get_rng())
    elif r == 974: st975 = jp_gen.copy(g)
    elif r == 1085:
        st1085 = jp_gen.copy(g)
        t1085 = (sj.pos, sj.yaw, sj.fvel, sj.action, sj.coins, get_lak(), get_rng())

# === TEST 1: +0f Stage 1 (r=496..578 stick tweaks + minor 1f jump tweaks) -> unique rng@578 with dp<60u ===
print("=== TEST 1: +0f r=496..578 RNG diversity with dp<60u ===")
py_rng = random.Random(123)
uniq578 = {}
for trial in range(400):
    jp_gen.copy_to(st496, g); sj.refresh_base()
    mods = {}
    if trial < 200:
        # 2-4 stick tweaks on r=496..560
        for _ in range(py_rng.randint(1, 4)):
            rr = py_rng.randint(496, 560)
            p = base_l22[rr]
            mods[rr] = (p.button, max(-127, min(127, p.stick_x + py_rng.randint(-40, 40))),
                                  max(-127, min(127, p.stick_y + py_rng.randint(-40, 40))))
    else:
        # 1-frame A toggle in 496..514 or 553..559 + small stick tweak
        rr = py_rng.choice(list(range(496, 515)) + [535, 537, 555, 557])
        p = base_l22[rr]
        mods[rr] = (p.button ^ 0x8000, p.stick_x, p.stick_y)
        for _ in range(2):
            r2 = py_rng.randint(496, 565)
            if r2 not in mods:
                p2 = base_l22[r2]
                mods[r2] = (p2.button, max(-127, min(127, p2.stick_x + py_rng.randint(-30, 30))),
                                       max(-127, min(127, p2.stick_y + py_rng.randint(-30, 30))))
    for r in range(496, 579):
        p = GamePad(*mods[r]) if r in mods else base_l22[r]
        g.step_game(p)
    dp = math.dist(sj.pos, t578[0])
    rg = get_rng()
    if rg != t578[6] and sj.action == t578[3] and sj.coins >= t578[4] and dp < 80:
        if rg not in uniq578 or dp < uniq578[rg][0]:
            uniq578[rg] = (dp, abs(s16diff(sj.yaw, t578[1])), abs(sj.fvel - t578[2]), mods)

print(f"Found {len(uniq578)} unique rng@578 with dp<80u (same_act, c>=31)!")
for rg, (dp, dy, dfv, mods) in sorted(uniq578.items(), key=lambda kv: kv[1][0]):
    jp_gen.copy_to(st578, g); sj.refresh_base()
    set_rng(rg)
    c642 = 0; mri2 = -1
    for r in range(579, 1360):
        g.step_game(base_l22[r])
        if r == 642: c642 = sj.coins
        elif r == 978: mri2 = get_obj_act(28)
    if (c642 >= 37 and mri2 == 3) or sj.coins >= 91:
        print(f"  STAGE1 HIT! dp={dp:5.1f} dy={dy:4d} dfv={dfv:.2f} rng=0x{rg:04x} -> c642={c642} mri2={mri2} c1359={sj.coins} L{sj.level}A{sj.area}")

# === TEST 2: +0f r=975..1085 RNG diversity with dp<80u -> check auto-grab Mr.I #2 (+5 -> c>=75)! ===
print("\n=== TEST 2: +0f r=975..1085 RNG diversity & auto-grab Mr.I #2 (+5)! ===")
uniq1085 = {}
for trial in range(500):
    jp_gen.copy_to(st975, g); sj.refresh_base()
    mods = {}
    if trial < 250:
        # stick tweaks on 975..1060
        for _ in range(py_rng.randint(1, 5)):
            rr = py_rng.randint(975, 1060)
            p = base_l22[rr]
            mods[rr] = (p.button, max(-127, min(127, p.stick_x + py_rng.randint(-50, 50))),
                                  max(-127, min(127, p.stick_y + py_rng.randint(-50, 50))))
    else:
        # 1-frame mini-hop or A-shift in 1015..1045 (flat ground U-turn!) or 981..1005
        rr = py_rng.choice(list(range(1015, 1046)) + [981, 982, 999, 1000, 1001, 1042, 1043, 1044])
        p = base_l22[rr]
        mods[rr] = (p.button ^ 0x8000, p.stick_x, p.stick_y)
        for _ in range(2):
            r2 = py_rng.randint(1010, 1070)
            if r2 not in mods:
                p2 = base_l22[r2]
                mods[r2] = (p2.button, max(-127, min(127, p2.stick_x + py_rng.randint(-40, 40))),
                                       max(-127, min(127, p2.stick_y + py_rng.randint(-40, 40))))
    for r in range(975, 1086):
        p = GamePad(*mods[r]) if r in mods else base_l22[r]
        g.step_game(p)
    dp = math.dist(sj.pos, t1085[0])
    rg = get_rng()
    if sj.action == t1085[3] and sj.coins >= t1085[4] and dp < 120:
        # Check actual continuation 1086..1100!
        if rg not in uniq1085 or dp < uniq1085[rg][0]:
            # Quick rollout 1086..1098 right here!
            for r in range(1086, 1098): g.step_game(base_l22[r])
            uniq1085[rg] = (dp, sj.coins, mods)

n_grab = sum(1 for v in uniq1085.values() if v[1] >= 75)
print(f"Found {len(uniq1085)} unique states at r=1085 with dp<120u; {n_grab} ALREADY AUTO-GRABBED MR.I #2 (c>=75)!")
for rg, (dp, c98, mods) in sorted(uniq1085.items(), key=lambda kv: kv[1][0]):
    if c98 >= 75:
        print(f"  STAGE2 AUTO-GRAB! dp1085={dp:5.1f} c1097={c98} rng1085=0x{rg:04x} mods={mods}")
