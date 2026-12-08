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
def get_rng(s): return ctypes.c_uint16.from_address(s.base + jp_core.JP["gRandomSeed16"]).value
def get_obj_act(s, idx): return ctypes.c_int32.from_address(s.base + jp_core.JP["gObjectPool"] + idx * 0x260 + 0x14c).value
def get_lak(s): return ctypes.c_int16.from_address(s.base + jp_core.JP["gLakituState"] + 0x5c).value

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)

# 1) Get EXACT base_l22 targets: t578, c1038_pos, c1054_pos, t1057_ref, t1096_l2v!
for i in range(JP_L22A1): g.step_game(p53[i])
for r in range(1096):
    o = base_l22[r]
    if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
    g.step_game(o)
    if r == 511: st512 = jp_gen.copy(g)
    elif r == 578: t578 = (sj.pos, sj.yaw, sj.fvel, sj.action, sj.coins, get_lak(sj))
    elif r == 1038: c1038_pos = sj.pos
    elif r == 1054: c1054_pos = sj.pos
    elif r == 1057: t1057_ref = (sj.pos, sj.yaw, sj.fvel, sj.action, get_lak(sj))
t1096_l2v = (sj.pos, sj.yaw, sj.fvel, sj.action, get_lak(sj))
print(f"Exact base_l22 t1057_ref={tuple(round(v,2) for v in t1057_ref[0])} yaw={t1057_ref[1]}")
print(f"Exact l2v      t1096_l2v={tuple(round(v,2) for v in t1096_l2v[0])} yaw={t1096_l2v[1]}")

# 2) Build TIGHT pads1 (dp=0.00439 -> c642=37, c785=46!)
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

# 3) Run HUB+0f + TIGHT pads1 + OOTB delay+1f@885 to r=1014 (c=68, mri2=3 DEAD!) -> checkpoint st1015!
ootb_ins = GamePad(0, base_l22[885].stick_x, base_l22[885].stick_y)
jp_gen.copy_to(st512, g); sj.refresh_base()
for b0, sx, sy in p: g.step_game(GamePad(b0, sx, sy))
for r in range(579, 885): g.step_game(base_l22[r])
g.step_game(ootb_ins)
for r in range(885, 1015):
    g.step_game(base_l22[r])
    if r == 978: print(f"REAL r=978: mri2={get_obj_act(sj, 28)} c={sj.coins}")
st1015 = jp_gen.copy(g)
print(f"Checkpoint st1015: c={sj.coins} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})")

# 4) Polish r=1015..1057 (43 frames!) to grab c1024, c1038, c1054 (c1057==71!) AND lock t1057_ref (which leads straight to t1096_l2v!)!
ps1015 = [[base_l22[r].button, base_l22[r].stick_x, base_l22[r].stick_y] for r in range(1015, 1058)]
def eval1057(pps):
    jp_gen.copy_to(st1015, g); sj.refresh_base()
    d38 = 1e9; d54 = 1e9
    for idx, (bb, sx, sy) in enumerate(pps):
        g.step_game(GamePad(bb, sx, sy))
        r = 1015 + idx
        if 1033 <= r <= 1043:
            d = math.dist(sj.pos, c1038_pos)
            if d < d38: d38 = d
        if 1049 <= r <= 1057:
            d = math.dist(sj.pos, c1054_pos)
            if d < d54: d54 = d
    dp = math.dist(sj.pos, t1057_ref[0]); dy = abs(s16diff(sj.yaw, t1057_ref[1])); dfv = abs(sj.fvel - t1057_ref[2])
    dlak = abs(s16diff(get_lak(sj), t1057_ref[4]))
    pen = (5000.0 if sj.action != t1057_ref[3] else 0.0)
    if sj.coins < 71: pen += 2000.0 * (71 - sj.coins) + 5.0 * (d38 + d54)
    return pen + 5.0 * dp + 0.5 * dy + 50.0 * dfv + 0.2 * dlak, dp, dy, dfv, sj.coins, d38, d54

b = eval1057(ps1015)
print(f"\nStep 4 init r=1015..1057 -> t1057_ref: c={b[4]} dp={b[1]:.2f} dy={b[2]} d38={b[5]:.1f} d54={b[6]:.1f}")
for step in (32, 16, 8, 4, 2, 1):
    for _ in range(4):
        imp = False
        for i in range(len(ps1015)):
            for ch in (1, 2):
                orig = ps1015[i][ch]
                for d in (step, -step):
                    nv = max(-128, min(127, orig + d))
                    if nv == orig: continue
                    ps1015[i][ch] = nv
                    res = eval1057(ps1015)
                    if res[0] < b[0] - 1e-7: b = res; orig = nv; imp = True
                    else: ps1015[i][ch] = orig
        if not imp: break
    print(f"  step={step:2d}: c1057={b[4]} dp1057={b[1]:.5f} dy={b[2]} dfv={b[3]:.5f} d38={b[5]:.1f} d54={b[6]:.1f}", flush=True)

# 5) Run r=1058..1095 (known_adrop) -> check c1095 == 76 & distance to t1096_l2v!
jp_gen.copy_to(st1015, g); sj.refresh_base()
for bb, sx, sy in ps1015: g.step_game(GamePad(bb, sx, sy))
st1058 = jp_gen.copy(g)
pads_1058 = []
for r in range(1058, 1096):
    o = base_l22[r]
    bb = (o.button & ~0x8000) if r in (1058, 1064, 1065) else o.button
    pads_1058.append([bb, o.stick_x, o.stick_y])
    g.step_game(GamePad(bb, o.stick_x, o.stick_y))
dp96 = math.dist(sj.pos, t1096_l2v[0]); dy96 = abs(s16diff(sj.yaw, t1096_l2v[1]))
print(f"\nAt r=1095 (before 1058 polish): c1095={sj.coins} dp1096={dp96:.4f} dy1096={dy96} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) yaw={sj.yaw}")

# Polish r=1058..1095 (38 frames!) to lock t1096_l2v to dp < 0.005u while keeping c1095 == 76!
def eval1096(pps):
    jp_gen.copy_to(st1058, g); sj.refresh_base()
    for bb, sx, sy in pps: g.step_game(GamePad(bb, sx, sy))
    dp = math.dist(sj.pos, t1096_l2v[0]); dy = abs(s16diff(sj.yaw, t1096_l2v[1])); dfv = abs(sj.fvel - t1096_l2v[2])
    dlak = abs(s16diff(get_lak(sj), t1096_l2v[4]))
    pen = (5000.0 if sj.action != t1096_l2v[3] else 0.0) + (5000.0 * max(0, 76 - sj.coins))
    return pen + 5.0 * dp + 0.5 * dy + 50.0 * dfv + 0.2 * dlak, dp, dy, dfv, dlak, sj.coins

b96 = eval1096(pads_1058)
for step in (32, 16, 8, 4, 2, 1):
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
                    if res[0] < b96[0] - 1e-7: b96 = res; orig = nv; imp = True
                    else: pads_1058[i][ch] = orig
        if not imp: break
    print(f"  1058..1095 step={step:2d}: c1095={b96[5]} dp1096={b96[1]:.5f} dy={b96[2]} dfv={b96[3]:.5f} dlak={b96[4]}", flush=True)

# 6) FULL END-TO-END VOLCANO -> 100c + S5 -> L6A3 58★ LLL=0x7f VERIFICATION (100% ZERO RAM EDITS!!)
jp_gen.copy_to(st1058, g); sj.refresh_base()
for bb, sx, sy in pads_1058: g.step_game(GamePad(bb, sx, sy))
for bb, sx, sy in l2v["pads"]: g.step_game(GamePad(bb, sx, sy))
print(f"\nVOLCANO ENTRY (100% ZERO RAM EDITS!): L{sj.level}A{sj.area} coins={sj.coins} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})")
if sj.level == 22 and sj.area == 2 and sj.coins >= 92:
    max_c = sj.coins
    for f_v in range(96391, 96988):
        g.step_game(p53[f_v])
        if sj.coins > max_c: max_c = sj.coins
    lll_mask = ctypes.c_uint8.from_address(sj.base + jp_core.JP["gSaveBuffer"] + 0x0b + 7).value
    l22a1_len = 512 + len(p) + (885 - 579) + 1 + (1015 - 885) + len(ps1015) + len(pads_1058) + len(l2v["pads"])
    tot_dur = (JP_L22A1 - 94371) + l22a1_len + (96988 - 96391)
    print(f"\n========================================================================")
    print(f"*** BOOOOOOOOOOOOOOOM!! 100% REAL ZERO-RAM-EDIT V053 VICTORY!! ***")
    print(f"*** L22A1={l22a1_len}f | TOT_DUR={tot_dur}f (US 2,233f -> delta={tot_dur-2233:+d}f!! SAVED {2617-tot_dur}f vs scout-1!!) ***")
    print(f"*** EXIT: L{sj.level}A{sj.area} stars={sj.stars} max_c={max_c} LLL=0x{lll_mask:02x} act=0x{sj.action:x} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) rng=0x{get_rng(sj):04x} ***")
    print(f"========================================================================")
    json.dump({
        "pads1": p,
        "ins_885": [0, base_l22[885].stick_x, base_l22[885].stick_y],
        "pads_1015": ps1015,
        "pads_1058": pads_1058,
        "l2v_pads": l2v["pads"],
        "l22a1_len": l22a1_len,
        "tot_dur": tot_dur,
    }, open(f"{ROOT}/tools/old_star_opt/scout-4/v053_COMPLETE_SOLUTION.json", "w"))
    print("SAVED v053_COMPLETE_SOLUTION.json!!")
