import os, sys, math, ctypes, json, random
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p53 = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-1/v053_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)
lk = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_lock_r382_mri1_red2.json"))
pab = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_patch_a2b.json"))
h1 = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_half1_87c_e2.json"))
l2v = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_link2_92c_VOLCANO.json"))
JP_L22A1 = 94659; US_L22A1 = 66235

base_l22 = []
for r in range(1360):
    if 264 <= r <= 382: base_l22.append(GamePad(*lk["pads"][r - 264]))
    elif 685 <= r <= 708: base_l22.append(GamePad(*pab["pads_b"][r - 685]))
    else: base_l22.append(pus[US_L22A1 + r])

def s16diff(a, b):
    d = (a - b) & 0xffff
    return d - 65536 if d >= 32768 else d

def lfsr_next(r):
    if r == 0x560a: r = 0
    s0 = ((r & 0xff) << 8) ^ r
    r = ((s0 & 0xff) << 8) | ((s0 & 0xff00) >> 8)
    s0 = ((s0 & 0xff) << 1) ^ r
    s1 = (s0 >> 1) ^ 0xff80
    if (s0 & 1) == 0: r = 0 if s1 == 0xaa55 else (s1 ^ 0x1ff4)
    else: r = s1 ^ 0x8180
    return r & 0xffff

seq = []; seen = {}; r = 0
while r not in seen:
    seen[r] = len(seq); seq.append(r); r = lfsr_next(r)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)

def get_rng(): return ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value
def set_rng(v): ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = v
def get_obj_act(idx): return ctypes.c_int32.from_address(sj.base + jp_core.JP["gObjectPool"] + idx * 0x260 + 0x14c).value
def get_lak(): return ctypes.c_int16.from_address(sj.base + jp_core.JP["gLakituState"] + 0x5c).value

for i in range(JP_L22A1 + 579):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
    if i == JP_L22A1 - 1: st0 = jp_gen.copy(g); rng0 = get_rng()
    if i == JP_L22A1 + 511: st512 = jp_gen.copy(g)
t1_pos = sj.pos; t1_yaw = sj.yaw; t1_fv = sj.fvel; t1_act = sj.action; t1_c = sj.coins; t1_lak = get_lak()
idx0 = seen[rng0]

def polish_pads1(init_p):
    ps = [list(x) for x in init_p]
    N1 = len(ps)
    def eval1(p):
        jp_gen.copy_to(st512, g); sj.refresh_base()
        for b, sx, sy in p: g.step_game(GamePad(b, sx, sy))
        dp = math.dist(sj.pos, t1_pos); dy = abs(s16diff(sj.yaw, t1_yaw)); dfv = abs(sj.fvel - t1_fv)
        dlak = abs(s16diff(get_lak(), t1_lak))
        act_pen = 0.0 if (sj.action & 0xfff) == (t1_act & 0xfff) else 5000.0
        c_pen = 0.0 if sj.coins >= t1_c else 500.0 * (t1_c - sj.coins)
        return dp + dy * 0.25 + dfv * 50.0 + dlak * 0.2 + act_pen + c_pen, dp, dy, dfv, sj.coins, get_rng()
    b1 = eval1(ps)
    for step in (10, 5, 2, 1):
        for _ in range(5):
            imp = False
            for idx in range(N1):
                for ci in (1, 2):
                    orig = ps[idx][ci]
                    for delta in (step, -step):
                        nv = max(-128, min(127, orig + delta))
                        if nv == orig: continue
                        ps[idx][ci] = nv
                        res = eval1(ps)
                        if res[0] < b1[0] - 1e-7: b1 = res; orig = nv; imp = True
                        else: ps[idx][ci] = orig
            if not imp: break
    return ps, b1

def test_full_end_to_end(ps, ew_list):
    for ew in ew_list:
        jp_gen.copy_to(st0, g); sj.refresh_base()
        set_rng(seq[(idx0 + 4 * ew) % len(seq)])
        c495 = c642 = c785 = c1095 = 0; mri2 = -1
        for r in range(512):
            g.step_game(base_l22[r])
            if r == 495: c495 = sj.coins
        for b, sx, sy in ps: g.step_game(GamePad(b, sx, sy))
        for r in range(579, 1096):
            o = base_l22[r]
            if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
            g.step_game(o)
            if r == 642: c642 = sj.coins
            elif r == 785: c785 = sj.coins
            elif r == 978: mri2 = get_obj_act(28)
            elif r == 1095: c1095 = sj.coins
        for b, sx, sy in l2v["pads"]: g.step_game(GamePad(b, sx, sy))
        volc_ok = (sj.level == 22 and sj.area == 2 and sj.coins >= 92)
        if volc_ok or (c642 >= 37 and mri2 == 3):
            print(f"    ew={ew:+2d}f: c495={c495} c642={c642} c785={c785} mri2={mri2} c1095={c1095} VOLC=L{sj.level}A{sj.area} c={sj.coins} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})")
        if volc_ok:
            # Play L22A2 verbatim p53[96391:96988]!
            max_c = sj.coins
            for f_v in range(96391, 96988):
                g.step_game(p53[f_v])
                if sj.coins > max_c: max_c = sj.coins
            lll_mask = ctypes.c_uint8.from_address(sj.base + jp_core.JP["gSaveBuffer"] + 0x0b + 7).value
            if sj.level == 6 and sj.area == 3 and sj.stars == 58 and lll_mask == 0x7f:
                return ew, (c495, c642, c785, mri2, c1095, max_c, sj.stars, lll_mask, get_rng())
    return None, None

# Trial 0: exact task-2413 polish!
ps0, b0 = polish_pads1(h1["pads1"])
print(f"Trial 0 (exact task-2413): dp={b0[1]:.5f} dy={b0[2]} dfv={b0[3]:.5f} c={b0[4]} rng580=0x{b0[5]:04x}")
ew_win, info = test_full_end_to_end(ps0, [0, -1, -2, -3, -4, 1, 2])
if ew_win is not None:
    out_path = f"{ROOT}/tools/old_star_opt/scout-4/v053_VICTORY_e2_pads1.json"
    json.dump({"extra_walk": ew_win, "ex1": 2, "pads1": ps0, "dp": b0[1], "dy": b0[2], "dfv": b0[3], "info": info}, open(out_path, "w"))
    print(f"\n*** BOOOOOOOOOOM!! FULL V053 VICTORY ON TRIAL 0!! ew={ew_win:+d}f TOTAL DELTA={28+ew_win:+d}f!! info={info} SAVED {out_path}!! ***")
    sys.exit(0)

# Otherwise try tiny A-shift / stick perturbations on ps0[0..45] and re-polish to dp < 0.008u!
py_rng = random.Random(99)
a_frames = [i for i in range(len(ps0)) if ps0[i][0] & 0x8000]
print("ps0 A-indices:", a_frames)
for trial in range(1, 25):
    cand = [list(x) for x in ps0]
    if trial <= 12:
        # Perturb 1-2 stick values on lava frames [0..40]
        for _ in range(2):
            idx = py_rng.randint(0, 42)
            ch = py_rng.choice([1, 2])
            cand[idx][ch] = max(-128, min(127, cand[idx][ch] + py_rng.choice([-40, -25, 25, 40])))
    else:
        # Shift 1 A-frame by +-1
        ai = a_frames[trial % len(a_frames)]
        sh = 1 if (trial % 2 == 0) else -1
        if 0 <= ai + sh < len(cand) - 10:
            cand[ai][0] &= ~0x8000
            cand[ai + sh][0] |= 0x8000
    ps, b = polish_pads1(cand)
    print(f"Trial {trial:2d}: dp={b[1]:.5f} dy={b[2]} dfv={b[3]:.5f} c={b[4]} rng580=0x{b[5]:04x}")
    if b[1] > 0.015 or b[4] < t1_c: continue
    ew_win, info = test_full_end_to_end(ps, [0, -1, -2, -3, -4, 1, 2])
    if ew_win is not None:
        out_path = f"{ROOT}/tools/old_star_opt/scout-4/v053_VICTORY_e2_pads1.json"
        json.dump({"extra_walk": ew_win, "ex1": 2, "pads1": ps, "dp": b[1], "dy": b[2], "dfv": b[3], "info": info}, open(out_path, "w"))
        print(f"\n*** BOOOOOOOOOOM!! FULL V053 VICTORY ON TRIAL {trial}!! ew={ew_win:+d}f TOTAL DELTA={28+ew_win:+d}f!! info={info} SAVED {out_path}!! ***")
        break
