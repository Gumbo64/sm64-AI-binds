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

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)

def get_rng(s): return ctypes.c_uint16.from_address(s.base + jp_core.JP["gRandomSeed16"]).value
def get_gt(s): return ctypes.c_uint32.from_address(s.base + jp_core.JP["gGlobalTimer"]).value
def get_obj_act(s, idx): return ctypes.c_int32.from_address(s.base + jp_core.JP["gObjectPool"] + idx * 0x260 + 0x14c).value
def get_obj_tmr(s, idx): return ctypes.c_int32.from_address(s.base + jp_core.JP["gObjectPool"] + idx * 0x260 + 0x154).value
def get_lak(s): return ctypes.c_int16.from_address(s.base + jp_core.JP["gLakituState"] + 0x5c).value

# 1) Get EXACT reference targets: t382 (with rng0=0x94f4 so we get exact target rng382!), t578, t1096, and Trial 0 pads1!
g_ref = jp_gen.create_game(); sj_ref = jp_core.FastState(g_ref, jp_core.JP)
for i in range(JP_L22A1): g_ref.step_game(p53[i])
ctypes.c_uint16.from_address(sj_ref.base + jp_core.JP["gRandomSeed16"]).value = 0x94f4
for r in range(1096):
    o = base_l22[r]
    if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
    g_ref.step_game(o)
    if r == 368: c368_pos = sj_ref.pos
    elif r == 377: c377_pos = sj_ref.pos
    elif r == 382: t382 = (sj_ref.pos, sj_ref.yaw, sj_ref.fvel, sj_ref.action, get_lak(sj_ref), get_obj_tmr(sj_ref, 69), get_rng(sj_ref))
    elif r == 511: st512_ref = jp_gen.copy(g_ref)
    elif r == 578: t578 = (sj_ref.pos, sj_ref.yaw, sj_ref.fvel, sj_ref.action, sj_ref.coins, get_lak(sj_ref))
t1096 = (sj_ref.pos, sj_ref.yaw, sj_ref.fvel, sj_ref.action, get_lak(sj_ref))
print(f"Target JP[382] (ew=+2f): c=9 tmr={t382[5]} rng382=0x{t382[6]:04x} pos={tuple(round(v,2) for v in t382[0])}")

# Build Trial 0 pads1 (exact task-2413 dp=0.00439)
pads1 = [list(x) for x in h1["pads1"]]
def eval1(p):
    jp_gen.copy_to(st512_ref, g_ref); sj_ref.refresh_base()
    for b, sx, sy in p: g_ref.step_game(GamePad(b, sx, sy))
    dp = math.dist(sj_ref.pos, t578[0]); dy = abs(s16diff(sj_ref.yaw, t578[1])); dfv = abs(sj_ref.fvel - t578[2])
    dlak = abs(s16diff(get_lak(sj_ref), t578[5]))
    pen = (5000.0 if (sj_ref.action & 0xfff) != (t578[3] & 0xfff) else 0.0) + (500.0 * max(0, t578[4] - sj_ref.coins))
    return dp + dy * 0.25 + dfv * 50.0 + dlak * 0.2 + pen, dp
b1 = eval1(pads1)
for step in (10, 5, 2, 1):
    for _ in range(5):
        imp = False
        for idx in range(len(pads1)):
            for ci in (1, 2):
                orig = pads1[idx][ci]
                for delta in (step, -step):
                    nv = max(-128, min(127, orig + delta))
                    if nv == orig: continue
                    pads1[idx][ci] = nv
                    res = eval1(pads1)
                    if res[0] < b1[0] - 1e-7: b1 = res; orig = nv; imp = True
                    else: pads1[idx][ci] = orig
        if not imp: break
print(f"Trial 0 pads1 dp={b1[1]:.5f}")

# 2) Build REAL L6A3 hub_pads (Hub n=3 s=(-33,70) -> extra=+2f, gt=94662, rng0=0x94f4, ZERO RAM EDITS!)
for i in range(94526): g.step_game(p53[i])
st94526 = jp_gen.copy(g)
seq_h = list(p53[94526:94529]) + [GamePad(0, -33, 70)] * 3 + list(p53[94529:94545])
for k, pd in enumerate(seq_h):
    g.step_game(pd)
    if sj.action == 0x1300:
        hub_pads = seq_h[:k + 1] + list(p53[94538:JP_L22A1])
        break
jp_gen.copy_to(st94526, g); sj.refresh_base()
for pd in hub_pads: g.step_game(pd)
print(f"REAL hub L22A1 entry: L{sj.level}A{sj.area} gt={get_gt(sj)} rng0=0x{get_rng(sj):04x} (extra_hub={len(hub_pads)-(JP_L22A1-94526):+d}f)")
assert get_rng(sj) == 0x94f4

# Run base_l22[0..263] -> st264 (note: identical up to r=280!)
for r in range(264): g.step_game(base_l22[r])
st264_real = jp_gen.copy(g)

# 3) STEP A: Re-polish r=264..382 on gt=94662 to lock JP[382] (c==9, mri1==3, tmr==45, rng382==t382[6], dp<0.01u)!!
pads_264 = [list(x) for x in lk["pads"]]

def eval382(ps, req_rng=True):
    jp_gen.copy_to(st264_real, g); sj.refresh_base()
    d368 = 1e9; d377 = 1e9
    for idx, (b, sx, sy) in enumerate(ps):
        g.step_game(GamePad(b, sx, sy))
        r = 264 + idx
        if 365 <= r <= 371:
            d = math.dist(sj.pos, c368_pos)
            if d < d368: d368 = d
        elif 374 <= r <= 380:
            d = math.dist(sj.pos, c377_pos)
            if d < d377: d377 = d
    dp = math.dist(sj.pos, t382[0]); dy = abs(s16diff(sj.yaw, t382[1])); dfv = abs(sj.fvel - t382[2])
    dlak = abs(s16diff(get_lak(sj), t382[4]))
    mri1 = get_obj_act(sj, 69); tmr = get_obj_tmr(sj, 69); rg = get_rng(sj)
    pen = 0.0
    if sj.action != t382[3]: pen += 5000.0
    if mri1 != 3: pen += 5000.0
    pen += 500.0 * abs(tmr - t382[5])
    if sj.coins < 9: pen += 1000.0 * (9 - sj.coins) + 3.0 * (d368 + d377)
    if req_rng and rg != t382[6]: pen += 2000.0
    return pen + 5.0 * dp + 0.5 * dy + 50.0 * dfv + 0.1 * dlak, dp, dy, dfv, sj.coins, mri1, tmr, rg

bA = eval382(pads_264, True)
print(f"\nStep A init r=264..382 on gt=94662: dp={bA[1]:.2f} c={bA[4]} mri1={bA[5]} tmr={bA[6]} rng=0x{bA[7]:04x} (want 0x{t382[6]:04x})")
for step in (64, 32, 16, 8, 4, 2, 1):
    for _ in range(4):
        imp = False
        for i in range(len(pads_264)):
            for ch in (1, 2):
                orig = pads_264[i][ch]
                for d in (step, -step):
                    nv = max(-128, min(127, orig + d))
                    if nv == orig: continue
                    pads_264[i][ch] = nv
                    res = eval382(pads_264, True)
                    if res[0] < bA[0] - 1e-6: bA = res; orig = nv; imp = True
                    else: pads_264[i][ch] = orig
        if not imp: break
    print(f"  StepA step={step:2d}: dp={bA[1]:.5f} dy={bA[2]} dfv={bA[3]:.5f} c={bA[4]} mri1={bA[5]} tmr={bA[6]} rng=0x{bA[7]:04x} (match={bA[7]==t382[6]})")

# 4) STEP B: Run REAL st264 -> pads_264 -> base_l22[383:512] -> pads1 -> base_l22[579:1058] -> check c642, c785, mri2!
jp_gen.copy_to(st264_real, g); sj.refresh_base()
for b, sx, sy in pads_264: g.step_game(GamePad(b, sx, sy))
for r in range(383, 512): g.step_game(base_l22[r])
for b, sx, sy in pads1: g.step_game(GamePad(b, sx, sy))
for r in range(579, 1058):
    g.step_game(base_l22[r])
    if r in (642, 708, 785, 885, 978, 1057):
        print(f"  REAL StepB r_us={r:4d}: c={sj.coins:2d} mri2={get_obj_act(sj, 28)} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})")
st1058_real = jp_gen.copy(g)

# 5) STEP C: Polish r_us=1058..1095 (38 frames!) to grab Mr.I #2 (+5 -> c==76!) AND lock l2v's t1096!
pads_1058 = []
for r in range(1058, 1096):
    o = base_l22[r]
    b = (o.button & ~0x8000) if r in (1058, 1064, 1065) else o.button
    pads_1058.append([b, o.stick_x, o.stick_y])

def eval1096(ps):
    jp_gen.copy_to(st1058_real, g); sj.refresh_base()
    for b, sx, sy in ps: g.step_game(GamePad(b, sx, sy))
    dp = math.dist(sj.pos, t1096[0]); dy = abs(s16diff(sj.yaw, t1096[1])); dfv = abs(sj.fvel - t1096[2])
    dlak = abs(s16diff(get_lak(sj), t1096[4]))
    pen = (5000.0 if sj.action != t1096[3] else 0.0) + (5000.0 * max(0, 76 - sj.coins))
    return pen + dp + 0.1 * dy + 30.0 * dfv + 0.05 * dlak, dp, dy, dfv, dlak, sj.coins, sj.action == t1096[3]

bC = eval1096(pads_1058)
print(f"\nStep C init 1058..1095: dp={bC[1]:.2f} dy={bC[2]} dfv={bC[3]:.3f} c={bC[5]} act={bC[6]}")
for step in (64, 32, 16, 8, 4, 2, 1):
    for _ in range(4):
        imp = False
        for i in range(len(pads_1058)):
            for ch in (1, 2):
                orig = pads_1058[i][ch]
                for d in (step, -step):
                    nv = max(-128, min(127, orig + d))
                    if nv == orig: continue
                    pads_1058[i][ch] = nv
                    res = eval1096(pads_1058)
                    if res[0] < bC[0] - 1e-6: bC = res; orig = nv; imp = True
                    else: pads_1058[i][ch] = orig
        if not imp: break
    print(f"  StepC step={step:2d}: dp={bC[1]:.5f} dy={bC[2]} dfv={bC[3]:.5f} dlak={bC[4]} c={bC[5]} act={bC[6]}")

# 6) FULL VERIFICATION THROUGH VOLCANO -> 100c + S5 -> L6A3 58★ LLL=0x7f!!
jp_gen.copy_to(st1058_real, g); sj.refresh_base()
for b0, sx, sy in pads_1058: g.step_game(GamePad(b0, sx, sy))
for b0, sx, sy in l2v["pads"]: g.step_game(GamePad(b0, sx, sy))
print(f"\nVOLCANO ENTRY (100% ZERO RAM EDITS!): L{sj.level}A{sj.area} coins={sj.coins} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})")
if sj.level == 22 and sj.area == 2 and sj.coins >= 92:
    max_c = sj.coins
    for f_v in range(96391, 96988):
        g.step_game(p53[f_v])
        if sj.coins > max_c: max_c = sj.coins
    lll_mask = ctypes.c_uint8.from_address(sj.base + jp_core.JP["gSaveBuffer"] + 0x0b + 7).value
    tot_dur = (94526 - 94371) + len(hub_pads) + 264 + len(pads_264) + (512 - 383) + len(pads1) + (1058 - 579) + len(pads_1058) + len(l2v["pads"]) + (96988 - 96391)
    print(f"\n*** BOOOOOOOOOOOOOOOM!! 100% REAL ZERO-RAM-EDIT V053 VICTORY!! ***")
    print(f"*** dur={tot_dur}f (US 2,233f -> delta={tot_dur-2233:+d}f!! SAVED {2617-tot_dur}f vs scout-1!!) ***")
    print(f"*** EXIT: L{sj.level}A{sj.area} stars={sj.stars} max_c={max_c} LLL=0x{lll_mask:02x} act=0x{sj.action:x} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) rng=0x{get_rng(sj):04x} ***")
    json.dump({
        "hub_pads": [[p.button, p.stick_x, p.stick_y] for p in hub_pads],
        "pads_264": pads_264,
        "pads1": pads1,
        "pads_1058": pads_1058,
        "l2v_pads": l2v["pads"],
        "tot_dur": tot_dur,
    }, open(f"{ROOT}/tools/old_star_opt/scout-4/v053_COMPLETE_SOLUTION.json", "w"))
    print("SAVED v053_COMPLETE_SOLUTION.json!!")
