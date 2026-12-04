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

# Get st512 and exact target JP[578]
for i in range(JP_L22A1 + 579):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
    if i == JP_L22A1 + 511: st512 = jp_gen.copy(g)
t1_pos = sj.pos; t1_yaw = sj.yaw; t1_fv = sj.fvel; t1_act = sj.action; t1_c = sj.coins; t1_lak = get_lak()

# Re-polish h1["pads1"] tightly (takes ~3 seconds!)
pads1 = [list(x) for x in h1["pads1"]]
N1 = len(pads1)

def eval1(pads):
    jp_gen.copy_to(st512, g); sj.refresh_base()
    for b, sx, sy in pads: g.step_game(GamePad(b, sx, sy))
    dp = math.dist(sj.pos, t1_pos)
    dy = abs(s16diff(sj.yaw, t1_yaw))
    dfv = abs(sj.fvel - t1_fv)
    dlak = abs(s16diff(get_lak(), t1_lak))
    pen = (5000.0 if sj.action != t1_act else 0.0) + (5000.0 * max(0, t1_c - sj.coins))
    return pen + dp + 0.25 * dy + 50.0 * dfv + 0.05 * dlak, dp, dy, dfv, dlak, sj.coins, get_rng()

best = eval1(pads1)
for step in (16, 8, 4, 2, 1):
    for _ in range(3):
        imp = False
        for i in range(N1):
            for ch in (1, 2):
                orig = pads1[i][ch]
                for d in (step, -step):
                    nv = max(-127, min(127, orig + d))
                    if nv == orig: continue
                    pads1[i][ch] = nv
                    res = eval1(pads1)
                    if res[0] < best[0] - 1e-6:
                        best = res; orig = nv; imp = True
                    else:
                        pads1[i][ch] = orig
        if not imp: break
print(f"Tight polished ex1=+2f: dp={best[1]:.5f} dy={best[2]} dfv={best[3]:.5f} c={best[5]} rng=0x{best[6]:04x}")

jp_gen.copy_to(st512, g); sj.refresh_base()
for b, sx, sy in pads1: g.step_game(GamePad(b, sx, sy))
st580_pol = jp_gen.copy(g)

# Check 40 random rng@580 on POLISHED ex1=+2f!
n_c37 = 0; n_mri3 = 0; n_both = 0; n_92 = 0
for k in range(40):
    rr = (0x1234 + k * 0x1337) & 0xffff
    jp_gen.copy_to(st580_pol, g); sj.refresh_base()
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
print(f"Polished ex1=+2f (40 random rng@580): c642>=37: {n_c37}, mri2==3: {n_mri3}, BOTH: {n_both}, direct_92c: {n_92}!")

# If n_both > 0, IMMEDIATELY vary small stick tweaks in early frames of pads1 (re-locking last 20 frames!) until we hit BOTH c642>=37 & mri2==3 (or direct 92c!)!
if n_both > 0:
    print("\nSearching tiny perturbations of polished ex1=+2f for ACTUAL c642>=37 & mri2==3!")
    def full_check(ps):
        jp_gen.copy_to(st512, g); sj.refresh_base()
        for b, sx, sy in ps: g.step_game(GamePad(b, sx, sy))
        dp = math.dist(sj.pos, t1_pos); dy = abs(s16diff(sj.yaw, t1_yaw)); dfv = abs(sj.fvel - t1_fv)
        if dp > 0.2 or dy > 2 or dfv > 0.05 or sj.action != t1_act or sj.coins < t1_c:
            return False, 0, -1, 0, 0, dp
        c642 = 0; mri2 = -1
        for r in range(579, 1360):
            g.step_game(base_l22[r])
            if r == 642: c642 = sj.coins
            elif r == 978: mri2 = get_obj_act(28)
        return (sj.level == 22 and sj.area == 2), c642, mri2, sj.coins, get_rng(), dp

    # Perturb frames 0..45 (A-toggles or small stick bumps) then re-polish ONLY frames 35..N1-1!
    import random
    rng_py = random.Random(42)
    found = None
    for trial in range(60):
        ps = [list(x) for x in pads1]
        # Make a small perturbation on 1-2 frames in [0..40]
        if trial < 30:
            idx = trial % 30
            ch = 1 if (trial // 15) == 0 else 2
            ps[idx][ch] = max(-127, min(127, ps[idx][ch] + rng_py.choice([-15, 15, -25, 25])))
        else:
            # 1-frame A shift near jumps
            a_idxs = [i for i in range(N1) if ps[i][0] & 0x8000]
            ai = a_idxs[trial % len(a_idxs)]
            sh = rng_py.choice([-1, 1])
            if 0 <= ai + sh < N1 - 15:
                ps[ai][0] &= ~0x8000
                ps[ai + sh][0] |= 0x8000
        # Fast re-polish on tail frames [max(0, 20)..N1-1]
        b0 = eval1(ps)
        for step in (16, 8, 4, 2, 1):
            for _ in range(2):
                imp = False
                for i in range(20, N1):
                    for ch in (1, 2):
                        orig = ps[i][ch]
                        for d in (step, -step):
                            nv = max(-127, min(127, orig + d))
                            if nv == orig: continue
                            ps[i][ch] = nv
                            res = eval1(ps)
                            if res[0] < b0[0] - 1e-6:
                                b0 = res; orig = nv; imp = True
                            else:
                                ps[i][ch] = orig
                if not imp: break
        ok, c642, mri2, c_end, _, dp = full_check(ps)
        if ok and c642 >= 37 and mri2 == 3:
            print(f"  *** FOUND STAGE 1 WINNER on trial {trial}: dp={dp:.5f} c642={c642} mri2={mri2} c_volcano={c_end}!! ***")
            found = ps
            out_path = f"{ROOT}/tools/old_star_opt/scout-4/v053_stage1_e2_87c_mri2dead.json"
            json.dump({"r_start": 512, "r_end_us": 578, "ex1": 2, "pads1": ps, "dp": dp, "c642": c642, "mri2": mri2, "c_volcano": c_end}, open(out_path, "w"))
            print(f"  SAVED {out_path}!")
            if c_end >= 92:
                print("  *** WAIT A SECOND: DIRECT 92 COINS!! ***")
            break
        elif trial % 10 == 0:
            print(f"  trial {trial:2d}: ok={ok} dp={dp:.4f} c642={c642} mri2={mri2} c_end={c_end}")
