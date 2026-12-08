import os, sys, math, ctypes, json, time
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p53 = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-1/v053_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)
lk = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_lock_r382_mri1_red2.json"))
pab = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_patch_a2b.json"))
h1 = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_half1_87c_e2.json"))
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

# CHECK 1: On ex1=+2f (v053_half1_87c_e2.json), test 30 random rng@580 values — how many get BOTH c642>=37 AND mri2==3?!
for i in range(JP_L22A1 + 512):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
st512 = jp_gen.copy(g)
for b, sx, sy in h1["pads1"]:
    g.step_game(GamePad(b, sx, sy))
st580_e2 = jp_gen.copy(g)
print(f"=== CHECK 1: ex1=+2f state at r_real=580: c={sj.coins} pos=({sj.pos[0]:.2f},{sj.pos[1]:.2f},{sj.pos[2]:.2f}) rng=0x{get_rng():04x} ===")

n_c37 = 0; n_mri3 = 0; n_both = 0; n_92 = 0
for k in range(40):
    rr = (0x1234 + k * 0x1337) & 0xffff
    jp_gen.copy_to(st580_e2, g); sj.refresh_base()
    set_rng(rr)
    c642 = 0; mri2 = -1
    for r in range(579, 1360):
        g.step_game(base_l22[r])
        if r == 642: c642 = sj.coins
        elif r == 978: mri2 = get_obj_act(28)
    if c642 >= 37: n_c37 += 1
    if mri2 == 3: n_mri3 += 1
    if c642 >= 37 and mri2 == 3: n_both += 1
    if sj.coins >= 92: n_92 += 1
print(f"Out of 40 random rng@580 on ex1=+2f: c642>=37: {n_c37}, mri2==3: {n_mri3}, BOTH: {n_both}, direct_92c: {n_92}!")

# CHECK 2: Prove r=1080..1185+ex2 (ex2=0,1,2,3,4) locks JP[1185] AFTER grabbing Mr.I #2's +5 Blue Coin!
# Use off=-10 (rng0 = 0xc35c) where c1080=71, mri2=3, and steer_1084_60_60 grabs Mr.I #2 at r=1092 (c=76)!
jp_gen.copy_to(st512, g); sj.refresh_base()
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_L22A1): g.step_game(p53[i])
st0 = jp_gen.copy(g)
# Get exact target JP[1185] on base_l22
for r in range(1186): g.step_game(base_l22[r])
t1185_pos = sj.pos; t1185_yaw = sj.yaw; t1185_fv = sj.fvel; t1185_act = sj.action; t1185_lak = get_lak()
print(f"\n=== CHECK 2: Lock JP[1185] from off=-10 (c1080=71) + Mr.I #2 (+5 -> 76) + 8 island coins (c1185=84 -> 92c Volcano!) ===")

# Build state at r=1080 on off=-10 (rng0=0xc35c)
jp_gen.copy_to(st0, g); sj.refresh_base()
set_rng(0xc35c)
for r in range(1080): g.step_game(base_l22[r])
st1080_m10 = jp_gen.copy(g)
print(f"off=-10 r=1080: c={sj.coins} mri2={get_obj_act(28)} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})")

for ex2 in (0, 2, 4, 6):
    # Init pads for r=1080..1185+ex2 (len = 106 + ex2)
    pads = []
    for k in range(106 + ex2):
        r_ref = min(1185, 1080 + k)
        p = base_l22[r_ref]
        if 1084 <= 1080 + k <= 1092:
            pads.append([p.button, 60, 60])
        elif k >= 106:
            pads.append([0, p.stick_x, p.stick_y])
        else:
            pads.append([p.button, p.stick_x, p.stick_y])
    # Shift the A-presses after 1092 by +ex2!
    # Wait: check which frames in base_l22[1080..1185] have A pressed!
    if ex2 == 0:
        a_frames = [r for r in range(1080, 1186) if base_l22[r].button & 0x8000]
        print(f"  base_l22 A-frames in 1080..1185: {a_frames}")
    # Shift all A-presses >= 1110 by +ex2
    for k in range(len(pads)):
        pads[k][0] &= ~0x8000
    for r in range(1080, 1186):
        if base_l22[r].button & 0x8000:
            k = (r - 1080) + (ex2 if r >= 1110 else 0)
            if 0 <= k < len(pads): pads[k][0] |= 0x8000

    def eval2(ps):
        jp_gen.copy_to(st1080_m10, g); sj.refresh_base()
        got_bc = False
        for idx, (b, sx, sy) in enumerate(ps):
            g.step_game(GamePad(b, sx, sy))
            if idx <= 20 and sj.coins >= 76: got_bc = True
        dp = math.dist(sj.pos, t1185_pos)
        dy = abs(s16diff(sj.yaw, t1185_yaw))
        dfv = abs(sj.fvel - t1185_fv)
        dlak = abs(s16diff(get_lak(), t1185_lak))
        pen = 0.0
        if not got_bc: pen += 50000.0
        if sj.action != t1185_act: pen += 5000.0
        if sj.coins < 84: pen += 2000.0 * (84 - sj.coins)
        return pen + dp + 0.1 * dy + 30.0 * dfv + 0.02 * dlak, dp, dy, dfv, sj.coins, got_bc, sj.action == t1185_act

    best = eval2(pads)
    N = len(pads)
    for step in (64, 32, 16, 8, 4, 2, 1):
        for rnd in range(2):
            imp = False
            for i in range(4, N):
                for ch in (1, 2):
                    orig = pads[i][ch]
                    for d in (step, -step):
                        nv = max(-127, min(127, orig + d))
                        if nv == orig: continue
                        pads[i][ch] = nv
                        res = eval2(pads)
                        if res[0] < best[0] - 1e-6:
                            best = res; orig = nv; imp = True
                        else:
                            pads[i][ch] = orig
            if not imp: break
    # Test full rollout to Volcano!
    jp_gen.copy_to(st1080_m10, g); sj.refresh_base()
    for b, sx, sy in pads: g.step_game(GamePad(b, sx, sy))
    for r in range(1186, 1360): g.step_game(base_l22[r])
    print(f"  ex2=+{ex2}f: dp={best[1]:.4f} dy={best[2]} dfv={best[3]:.4f} c1185={best[4]} bc={best[5]} act={best[6]} -> END L{sj.level}A{sj.area} c={sj.coins} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})")
    if sj.level == 22 and sj.area == 2 and sj.coins >= 92:
        print(f"  *** 92-COIN VOLCANO ENTRY PROVEN AT ex2=+{ex2}f!! ***")
        break
