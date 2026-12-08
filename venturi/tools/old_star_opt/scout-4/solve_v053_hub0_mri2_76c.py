import os, sys, math, ctypes, json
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

def get_obj_act(s, idx): return ctypes.c_int32.from_address(s.base + jp_core.JP["gObjectPool"] + idx * 0x260 + 0x14c).value
def get_obj_tmr(s, idx): return ctypes.c_int32.from_address(s.base + jp_core.JP["gObjectPool"] + idx * 0x260 + 0x154).value
def get_lak(s): return ctypes.c_int16.from_address(s.base + jp_core.JP["gLakituState"] + 0x5c).value

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)

for i in range(JP_L22A1): g.step_game(p53[i])
for r in range(726):
    g.step_game(base_l22[r])
    if r == 511: st512 = jp_gen.copy(g)
    elif r == 578: t578 = (sj.pos, sj.yaw, sj.fvel, sj.action, sj.coins, get_lak(sj))
    elif r == 722: c722_pos = sj.pos

# Polish pads1 tightly (step 10,5,2,1, 5 iters -> like task-2809!) AND check c642, c785, mri2, c1095!
p = [list(x) for x in h1["pads1"]]
def eval1(pp):
    jp_gen.copy_to(st512, g); sj.refresh_base()
    for b, sx, sy in pp: g.step_game(GamePad(b, sx, sy))
    dp = math.dist(sj.pos, t578[0]); dy = abs(s16diff(sj.yaw, t578[1])); dfv = abs(sj.fvel - t578[2])
    dlak = abs(s16diff(get_lak(sj), t578[5]))
    pen = (5000.0 if (sj.action & 0xfff) != (t578[3] & 0xfff) else 0.0) + (500.0 * max(0, t578[4] - sj.coins))
    return dp + dy * 0.25 + dfv * 50.0 + dlak * 0.2 + pen, dp

b1 = eval1(p)
for step in (10, 5, 2, 1):
    for _ in range(5):
        imp = False
        for idx in range(len(p)):
            for ci in (1, 2):
                orig = p[idx][ci]
                for delta in (step, -step):
                    nv = max(-128, min(127, orig + delta))
                    if nv == orig: continue
                    p[idx][ci] = nv
                    res = eval1(p)
                    if res[0] < b1[0] - 1e-7: b1 = res; orig = nv; imp = True
                    else: p[idx][ci] = orig
        if not imp: break

jp_gen.copy_to(st512, g); sj.refresh_base()
for b0, sx, sy in p: g.step_game(GamePad(b0, sx, sy))
for r in range(579, 1096):
    o = base_l22[r]
    if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
    g.step_game(o)
    if r == 642: c642 = sj.coins
    elif r == 785: c785 = sj.coins
    elif r == 949: st950_tight = jp_gen.copy(g)
    elif r == 978: mri2 = get_obj_act(sj, 28); tmr2 = get_obj_tmr(sj, 28)
    elif r == 985: t985_tight = (sj.pos, sj.yaw, sj.fvel, sj.action, get_lak(sj))
print(f"TIGHT pads1 (10,5,2,1): dp={b1[1]:.5f} c642={c642} c785={c785} mri2={mri2} tmr2={tmr2} c1095={sj.coins}")
if c642 == 37 and c785 == 46 and mri2 == 3 and sj.coins == 76:
    out = f"{ROOT}/tools/old_star_opt/scout-4/v053_REAL_HALF1_76c.json"
    json.dump({"extra_hub": 0, "pads1": p, "r_patch": None, "pads_patch": None,
               "st1096": {"pos": list(sj.pos), "yaw": sj.yaw, "fv": sj.fvel, "act": sj.action, "lak": get_lak(sj), "coins": sj.coins}}, open(out, "w"))
    print(f"*** INSTANT BOOOOOOOM ON TIGHT pads1!! SAVED {out}!! ***")
    sys.exit(0)

# If tight pads1 has c642=37 and c785=46, check why mri2!=3 and polish r=950..985 (36 frames!) to kill mri2!
if c642 == 37 and c785 == 46:
    print("Polishing r=950..985 (36 frames) on TIGHT pads1 to kill Mr.I #2 (mri2==3) -> c1095==76!")
    # First get tr0's exact target state at r=985 (where mri2==3 & c1095==75!)
    p0 = [list(x) for x in h1["pads1"]]
    b0 = eval1(p0)
    for step in (8, 4, 2, 1):
        for _ in range(3):
            imp = False
            for idx in range(len(p0)):
                for ci in (1, 2):
                    orig = p0[idx][ci]
                    for delta in (step, -step):
                        nv = max(-128, min(127, orig + delta))
                        if nv == orig: continue
                        p0[idx][ci] = nv
                        res = eval1(p0)
                        if res[0] < b0[0] - 1e-7: b0 = res; orig = nv; imp = True
                        else: p0[idx][ci] = orig
            if not imp: break
    jp_gen.copy_to(st512, g); sj.refresh_base()
    for bb, sx, sy in p0: g.step_game(GamePad(bb, sx, sy))
    for r in range(579, 986):
        g.step_game(base_l22[r])
        if r == 978: print(f"  tr0 ref r=978: mri2={get_obj_act(sj,28)} tmr={get_obj_tmr(sj,28)}")
        if r == 985: t985_win = (sj.pos, sj.yaw, sj.fvel, sj.action, get_lak(sj), get_obj_tmr(sj, 28))

    # Print difference at r=950..980
    jp_gen.copy_to(st950_tight, g); sj.refresh_base()
    for r in range(950, 986):
        g.step_game(base_l22[r])
        if r in (960, 970, 974, 976, 978, 980, 985):
            # Mr I #2's oMrISpinAmount is offset 0x104 (f32) or 0xf4..0x110 in object struct
            mri_spin = ctypes.c_int32.from_address(sj.base + jp_core.JP["gObjectPool"] + 28 * 0x260 + 0x104).value
            print(f"  tight r={r}: mri2={get_obj_act(sj,28)} tmr={get_obj_tmr(sj,28)} spin={mri_spin} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})")

    p950 = [[base_l22[r].button, base_l22[r].stick_x, base_l22[r].stick_y] for r in range(950, 986)]
    def eval985(ps):
        jp_gen.copy_to(st950_tight, g); sj.refresh_base()
        max_spin = 0
        for idx, (bb, sx, sy) in enumerate(ps):
            g.step_game(GamePad(bb, sx, sy))
            sp = abs(ctypes.c_int32.from_address(sj.base + jp_core.JP["gObjectPool"] + 28 * 0x260 + 0x104).value)
            if sp > max_spin: max_spin = sp
        m2 = get_obj_act(sj, 28); tm = get_obj_tmr(sj, 28)
        dp = math.dist(sj.pos, t985_win[0]); dy = abs(s16diff(sj.yaw, t985_win[1])); dfv = abs(sj.fvel - t985_win[2])
        dlak = abs(s16diff(get_lak(sj), t985_win[4]))
        pen = 0.0
        if m2 != 3: pen += 5000.0 - max_spin * 0.01
        else: pen += 200.0 * abs(tm - t985_win[5])
        if sj.action != t985_win[3]: pen += 3000.0
        if sj.coins < 67: pen += 1000.0 * (67 - sj.coins)
        return pen + dp + 0.1 * dy + 20.0 * dfv + 0.05 * dlak, dp, m2, tm, sj.coins, max_spin

    b9 = eval985(p950)
    print(f"Init p950..985: mri2={b9[2]} tmr={b9[3]} max_spin={b9[5]} dp={b9[1]:.2f} c={b9[4]}")
    for step in (32, 16, 8, 4, 2, 1):
        for _ in range(3):
            imp = False
            for i in range(len(p950)):
                for ch in (1, 2):
                    orig = p950[i][ch]
                    for d in (step, -step):
                        nv = max(-128, min(127, orig + d))
                        if nv == orig: continue
                        p950[i][ch] = nv
                        res = eval985(p950)
                        if res[0] < b9[0] - 1e-6: b9 = res; orig = nv; imp = True
                        else: p950[i][ch] = orig
            if not imp: break
        print(f"  step={step:2d}: mri2={b9[2]} tmr={b9[3]} max_spin={b9[5]} dp={b9[1]:.4f} c={b9[4]}", flush=True)

    # Full check r=986..1095!
    jp_gen.copy_to(st950_tight, g); sj.refresh_base()
    for bb, sx, sy in p950: g.step_game(GamePad(bb, sx, sy))
    m2_end = get_obj_act(sj, 28)
    for r in range(986, 1096):
        o = base_l22[r]
        if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
        g.step_game(o)
    print(f"\nFULL CHECK TIGHT+p950: mri2={m2_end} c1095={sj.coins} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) yaw={sj.yaw} fv={sj.fvel:.2f} act=0x{sj.action:x}")
    if sj.coins == 76 and m2_end == 3:
        out = f"{ROOT}/tools/old_star_opt/scout-4/v053_REAL_HALF1_76c.json"
        json.dump({"extra_hub": 0, "pads1": p, "r_patch": [950, 985], "pads_patch": p950,
                   "st1096": {"pos": list(sj.pos), "yaw": sj.yaw, "fv": sj.fvel, "act": sj.action, "lak": get_lak(sj), "coins": sj.coins}}, open(out, "w"))
        print(f"*** BOOOOOOOM!! SAVED 100% REAL ZERO-RAM-EDIT HUB+0f 76-COIN HALF 1 -> {out}!! ***")
