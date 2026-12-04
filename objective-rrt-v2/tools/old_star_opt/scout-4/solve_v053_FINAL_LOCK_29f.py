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

# 1) Record EXACT l2v trajectory (coins + target state at k=100 and k=134 -> where l2v is on flat ground!)
for i in range(JP_L22A1): g.step_game(p53[i])
ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = 0xc35c
for r in range(1096):
    o = base_l22[r]
    if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
    g.step_game(o)
    if r == 511: st512_tmp = None
    elif r == 1038: c1038_pos = sj.pos
    elif r == 1054: c1054_pos = sj.pos
    elif r == 1057: t1057_ref = (sj.pos, sj.yaw, sj.fvel, sj.action, get_lak(sj))

l2_coins = []; prev_c = sj.coins
l2_states = {}
for k, (bb, sx, sy) in enumerate(l2v["pads"]):
    g.step_game(GamePad(bb, sx, sy))
    if sj.coins > prev_c: l2_coins.append((k, sj.coins, sj.pos))
    if k in (80, 99, 110, 125, 134):
        l2_states[k] = (sj.pos, sj.yaw, sj.fvel, sj.action, sj.coins, get_lak(sj))
    prev_c = sj.coins
print(f"l2v ref: len={len(l2v['pads'])} end=L{sj.level}A{sj.area} c={sj.coins}, coins_by_k={[(k,c) for k,c,_ in l2_coins]}")
K_LOCK = 134
t_lock = l2_states[K_LOCK]
c_before_lock = [(k, pos) for k, _, pos in l2_coins if k <= K_LOCK]
print(f"Lock target k={K_LOCK}: c={t_lock[4]} act=0x{t_lock[3]:x} pos={tuple(round(v,2) for v in t_lock[0])} yaw={t_lock[1]} fv={t_lock[2]:.2f}")

# 2) Rebuild REAL HUB+0f + TIGHT pads1 + OOTB delay+1f@885 + ps1015 -> st1096_real (c=76!)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_L22A1): g.step_game(p53[i])
for r in range(579):
    g.step_game(base_l22[r])
    if r == 511: st512 = jp_gen.copy(g)
    elif r == 578: t578 = (sj.pos, sj.yaw, sj.fvel, sj.action, sj.coins, get_lak(sj))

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

ootb_ins = GamePad(0, base_l22[885].stick_x, base_l22[885].stick_y)
jp_gen.copy_to(st512, g); sj.refresh_base()
for b0, sx, sy in p: g.step_game(GamePad(b0, sx, sy))
for r in range(579, 885): g.step_game(base_l22[r])
g.step_game(ootb_ins)
for r in range(885, 1015): g.step_game(base_l22[r])
st1015 = jp_gen.copy(g)

# Step A: Polish r=1015..1057 (exact task-3061 -> c1057=71!)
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
    return pen + 5.0 * dp + 0.5 * dy + 50.0 * dfv + 0.2 * dlak, dp, sj.coins
b4 = eval1057(ps1015)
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
                    if res[0] < b4[0] - 1e-7: b4 = res; orig = nv; imp = True
                    else: ps1015[i][ch] = orig
        if not imp: break

# Step B: Advance r=1058..1095 (known_adrop -> c1095==76!!) -> checkpoint st1096_real!
jp_gen.copy_to(st1015, g); sj.refresh_base()
for bb, sx, sy in ps1015: g.step_game(GamePad(bb, sx, sy))
pads_1058 = []
for r in range(1058, 1096):
    o = base_l22[r]
    bb = (o.button & ~0x8000) if r in (1058, 1064, 1065) else o.button
    pads_1058.append([bb, o.stick_x, o.stick_y])
    g.step_game(GamePad(bb, o.stick_x, o.stick_y))
st1096_real = jp_gen.copy(g)
print(f"REAL ZERO-RAM-EDIT st1096_real: c={sj.coins} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) yaw={sj.yaw} act=0x{sj.action:x}")
assert sj.coins == 76

# Step C: Polish l2v["pads"][:K_LOCK+1] (135 frames, ZERO extra frames!!) to lock t_lock (k=134, c=84)!!
l2_head = [list(x) for x in l2v["pads"][:K_LOCK + 1]]
l2_tail = [list(x) for x in l2v["pads"][K_LOCK + 1:]]

def eval_l2head(pps):
    jp_gen.copy_to(st1096_real, g); sj.refresh_base()
    min_ds = [1e9] * len(c_before_lock)
    for bb, sx, sy in pps:
        g.step_game(GamePad(bb, sx, sy))
        mp = sj.pos
        for ci, (_, cp) in enumerate(c_before_lock):
            d = math.dist(mp, cp)
            if d < min_ds[ci]: min_ds[ci] = d
    dp = math.dist(sj.pos, t_lock[0]); dy = abs(s16diff(sj.yaw, t_lock[1])); dfv = abs(sj.fvel - t_lock[2])
    dlak = abs(s16diff(get_lak(sj), t_lock[5]))
    pen = (5000.0 if sj.action != t_lock[3] else 0.0)
    if sj.coins < t_lock[4]: pen += 2000.0 * (t_lock[4] - sj.coins) + 5.0 * sum(min_ds)
    return pen + 5.0 * dp + 0.5 * dy + 50.0 * dfv + 0.2 * dlak, dp, dy, dfv, dlak, sj.coins, sj.action == t_lock[3]

bL = eval_l2head(l2_head)
print(f"\nStep C init l2_head (0..{K_LOCK}): c={bL[5]}/{t_lock[4]} dp={bL[1]:.2f} dy={bL[2]} act_ok={bL[6]}")
for step in (64, 32, 16, 8, 4, 2, 1):
    for _ in range(4):
        imp = False
        for i in range(len(l2_head)):
            for ch in (1, 2):
                orig = l2_head[i][ch]
                for d in (step, -step):
                    nv = max(-128, min(127, orig + d))
                    if nv == orig: continue
                    l2_head[i][ch] = nv
                    res = eval_l2head(l2_head)
                    if res[0] < bL[0] - 1e-7: bL = res; orig = nv; imp = True
                    else: l2_head[i][ch] = orig
        if not imp: break
    print(f"  step={step:2d}: c={bL[5]}/{t_lock[4]} dp={bL[1]:.5f} dy={bL[2]} dfv={bL[3]:.5f} dlak={bL[4]} act_ok={bL[6]}", flush=True)

# Step D: FULL END-TO-END VERIFICATION THROUGH L22A2 VOLCANO -> 100c + S5 -> L6A3 58★ LLL=0x7f!!
jp_gen.copy_to(st1096_real, g); sj.refresh_base()
for bb, sx, sy in l2_head: g.step_game(GamePad(bb, sx, sy))
for bb, sx, sy in l2_tail: g.step_game(GamePad(bb, sx, sy))
print(f"\nVOLCANO ENTRY (100% REAL ZERO RAM EDITS!!): L{sj.level}A{sj.area} coins={sj.coins} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})")
if sj.level == 22 and sj.area == 2 and sj.coins >= 92:
    max_c = sj.coins
    for f_v in range(96391, 96988):
        g.step_game(p53[f_v])
        if sj.coins > max_c: max_c = sj.coins
    lll_mask = ctypes.c_uint8.from_address(sj.base + jp_core.JP["gSaveBuffer"] + 0x0b + 7).value
    l2_full = l2_head + l2_tail
    l22a1_len = 512 + len(p) + (885 - 579) + 1 + (1015 - 885) + len(ps1015) + len(pads_1058) + len(l2_full)
    tot_dur = (JP_L22A1 - 94371) + l22a1_len + (96988 - 96391)
    print(f"\n========================================================================")
    print(f"*** BOOOOOOOOOOOOOOOOOM!! 100% REAL ZERO-RAM-EDIT V053 VICTORY!! ***")
    print(f"*** L22A1={l22a1_len}f | TOT_DUR={tot_dur}f (US 2,233f -> delta={tot_dur-2233:+d}f!! SAVED {2617-tot_dur}f vs scout-1!!) ***")
    print(f"*** EXIT: L{sj.level}A{sj.area} stars={sj.stars} max_c={max_c} LLL=0x{lll_mask:02x} act=0x{sj.action:x} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) rng=0x{get_rng(sj):04x} ***")
    print(f"========================================================================")
    json.dump({
        "pads1": p,
        "ins_885": [0, base_l22[885].stick_x, base_l22[885].stick_y],
        "pads_1015": ps1015,
        "pads_1058": pads_1058,
        "l2_full": l2_full,
        "l22a1_len": l22a1_len,
        "tot_dur": tot_dur,
    }, open(f"{ROOT}/tools/old_star_opt/scout-4/v053_COMPLETE_SOLUTION.json", "w"))
    print("SAVED v053_COMPLETE_SOLUTION.json!!")
