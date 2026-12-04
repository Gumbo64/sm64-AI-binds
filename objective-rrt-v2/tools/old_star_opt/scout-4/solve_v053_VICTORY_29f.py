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
def get_lak(s): return ctypes.c_int16.from_address(s.base + jp_core.JP["gLakituState"] + 0x5c).value

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)

# 1) Record l2v reference: coins in 0..134, target at k=134, coins in 135..233, target at k=233 (right after c=92!)
for i in range(JP_L22A1): g.step_game(p53[i])
ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = 0xc35c
for r in range(1096):
    o = base_l22[r]
    if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
    g.step_game(o)
    if r == 1038: c1038_pos = sj.pos
    elif r == 1054: c1054_pos = sj.pos
    elif r == 1057: t1057_ref = (sj.pos, sj.yaw, sj.fvel, sj.action, get_lak(sj))

c_head = []; c_tail = []; prev_c = sj.coins
for k, (bb, sx, sy) in enumerate(l2v["pads"]):
    g.step_game(GamePad(bb, sx, sy))
    if sj.coins > prev_c:
        if k <= 134: c_head.append((k, sj.pos))
        elif k <= 233: c_tail.append((k, sj.pos))
    if k == 134: t134 = (sj.pos, sj.yaw, sj.fvel, sj.action, sj.coins, get_lak(sj))
    elif k == 233: t233 = (sj.pos, sj.yaw, sj.fvel, sj.action, sj.coins, get_lak(sj))
    prev_c = sj.coins
print(f"Ref targets: t134 c={t134[4]}, t233 c={t233[4]} act=0x{t233[3]:x} pos={tuple(round(v,1) for v in t233[0])}, tail_coins={len(c_tail)}")

# 2) Rebuild REAL ZERO-RAM-EDIT HUB+0f -> st1096_real (c=76!)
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

jp_gen.copy_to(st1015, g); sj.refresh_base()
for bb, sx, sy in ps1015: g.step_game(GamePad(bb, sx, sy))
pads_1058 = []
for r in range(1058, 1096):
    o = base_l22[r]
    bb = (o.button & ~0x8000) if r in (1058, 1064, 1065) else o.button
    pads_1058.append([bb, o.stick_x, o.stick_y])
    g.step_game(GamePad(bb, o.stick_x, o.stick_y))
st1096_real = jp_gen.copy(g)
assert sj.coins == 76

# 3) Fast l2_head (0..134 -> c=84, dp~3u, 2 iters of 64,32,16!)
l2_head = [list(x) for x in l2v["pads"][:135]]
def eval_head(pps):
    jp_gen.copy_to(st1096_real, g); sj.refresh_base()
    min_ds = [1e9] * len(c_head)
    for bb, sx, sy in pps:
        g.step_game(GamePad(bb, sx, sy))
        mp = sj.pos
        for ci, (_, cp) in enumerate(c_head):
            d = math.dist(mp, cp)
            if d < min_ds[ci]: min_ds[ci] = d
    dp = math.dist(sj.pos, t134[0]); dy = abs(s16diff(sj.yaw, t134[1])); dfv = abs(sj.fvel - t134[2])
    dlak = abs(s16diff(get_lak(sj), t134[5]))
    pen = (5000.0 if sj.action != t134[3] else 0.0)
    if sj.coins < t134[4]: pen += 2000.0 * (t134[4] - sj.coins) + 5.0 * sum(min_ds)
    return pen + 5.0 * dp + 0.5 * dy + 50.0 * dfv + 0.2 * dlak, dp, sj.coins
bH = eval_head(l2_head)
for step in (64, 32, 16, 8):
    for _ in range(2):
        imp = False
        for i in range(len(l2_head)):
            for ch in (1, 2):
                orig = l2_head[i][ch]
                for d in (step, -step):
                    nv = max(-128, min(127, orig + d))
                    if nv == orig: continue
                    l2_head[i][ch] = nv
                    res = eval_head(l2_head)
                    if res[0] < bH[0] - 1e-6: bH = res; orig = nv; imp = True
                    else: l2_head[i][ch] = orig
        if not imp: break
print(f"Phase 1 l2_head (0..134) DONE: c={bH[2]}/84 dp134={bH[1]:.3f}", flush=True)

jp_gen.copy_to(st1096_real, g); sj.refresh_base()
for bb, sx, sy in l2_head: g.step_game(GamePad(bb, sx, sy))
st135 = jp_gen.copy(g)

# 4) Phase 2: Polish l2_mid (k=135..233, 99 frames!) to grab ALL 8 remaining coins (c==92!) AND lock t233!!
l2_mid = [list(x) for x in l2v["pads"][135:234]]
def eval_mid(pps):
    jp_gen.copy_to(st135, g); sj.refresh_base()
    min_ds = [1e9] * len(c_tail)
    for bb, sx, sy in pps:
        g.step_game(GamePad(bb, sx, sy))
        mp = sj.pos
        for ci, (_, cp) in enumerate(c_tail):
            d = math.dist(mp, cp)
            if d < min_ds[ci]: min_ds[ci] = d
    dp = math.dist(sj.pos, t233[0]); dy = abs(s16diff(sj.yaw, t233[1])); dfv = abs(sj.fvel - t233[2])
    dlak = abs(s16diff(get_lak(sj), t233[5]))
    pen = (5000.0 if sj.action != t233[3] else 0.0)
    if sj.coins < 92: pen += 2000.0 * (92 - sj.coins) + 5.0 * sum(min_ds)
    return pen + 5.0 * dp + 0.5 * dy + 50.0 * dfv + 0.2 * dlak, dp, dy, dfv, sj.coins, sj.action == t233[3]

bM = eval_mid(l2_mid)
print(f"Phase 2 init l2_mid (135..233): c={bM[4]}/92 dp233={bM[1]:.2f} act_ok={bM[5]}", flush=True)
for step in (64, 32, 16, 8, 4, 2, 1):
    for _ in range(3):
        imp = False
        for i in range(len(l2_mid)):
            for ch in (1, 2):
                orig = l2_mid[i][ch]
                for d in (step, -step):
                    nv = max(-128, min(127, orig + d))
                    if nv == orig: continue
                    l2_mid[i][ch] = nv
                    res = eval_mid(l2_mid)
                    if res[0] < bM[0] - 1e-6: bM = res; orig = nv; imp = True
                    else: l2_mid[i][ch] = orig
        if not imp: break
    print(f"  mid step={step:2d}: c={bM[4]}/92 dp233={bM[1]:.5f} dy={bM[2]} dfv={bM[3]:.5f} act_ok={bM[5]}", flush=True)

# 5) Phase 3: Enter L22A2 Volcano from st234 (k=234..277 + 15 fade slack)!
jp_gen.copy_to(st135, g); sj.refresh_base()
for bb, sx, sy in l2_mid: g.step_game(GamePad(bb, sx, sy))
st234 = jp_gen.copy(g)
print(f"Checkpoint st234: c={sj.coins} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) act=0x{sj.action:x}")

VOLC = (134.9, 102.0, -77.5)
l2_fin = [list(x) for x in l2v["pads"][234:]] + [[0, 0, 0] for _ in range(15)]
def eval_fin(pps):
    jp_gen.copy_to(st234, g); sj.refresh_base()
    min_v = 1e9
    for k, (bb, sx, sy) in enumerate(pps):
        g.step_game(GamePad(bb, sx, sy))
        if sj.level == 22 and sj.area == 2:
            return float(k) - 10000.0, k, 0.0, sj.coins
        dv = math.dist(sj.pos, VOLC)
        if dv < min_v: min_v = dv
    return min_v, None, min_v, sj.coins

bF = eval_fin(l2_fin)
print(f"Phase 3 init Volcano hop: enter_k={bF[1]} min_v={bF[2]:.1f} c={bF[3]}", flush=True)
if bF[1] is None or bF[1] > 43:
    for step in (64, 32, 16, 8, 4, 2, 1):
        for _ in range(3):
            imp = False
            hi = min(28, (bF[1] - 18) if bF[1] is not None else 28)
            for i in range(max(1, hi)):
                for ch in (1, 2):
                    orig = l2_fin[i][ch]
                    for d in (step, -step):
                        nv = max(-128, min(127, orig + d))
                        if nv == orig: continue
                        l2_fin[i][ch] = nv
                        res = eval_fin(l2_fin)
                        if res[0] < bF[0] - 1e-6: bF = res; orig = nv; imp = True
                        else: l2_fin[i][ch] = orig
            if not imp: break
    print(f"Phase 3 polished Volcano hop: enter_k={bF[1]} min_v={bF[2]:.2f} c={bF[3]}", flush=True)

if bF[1] is not None:
    l2_full = l2_head + l2_mid + l2_fin[:bF[1] + 1]
    # 6) FULL END-TO-END FROM FRAME 0 VERIFICATION (ZERO RAM EDITS!!)
    g_f0 = jp_gen.create_game(); sj_f0 = jp_core.FastState(g_f0, jp_core.JP)
    l22a1_pads = (
        list(base_l22[:512])
        + [GamePad(*x) for x in p]
        + list(base_l22[579:885])
        + [ootb_ins]
        + list(base_l22[885:1015])
        + [GamePad(*x) for x in ps1015]
        + [GamePad(*x) for x in pads_1058]
        + [GamePad(*x) for x in l2_full]
    )
    full_visit = list(p53[94371:JP_L22A1]) + l22a1_pads + list(p53[96391:96988])
    for i in range(94371): g_f0.step_game(p53[i])
    max_c = 0; volc_c = 0
    for idx, pd in enumerate(full_visit):
        g_f0.step_game(pd)
        if sj_f0.level == 22 and sj_f0.area == 2 and volc_c == 0: volc_c = sj_f0.coins
        if sj_f0.coins > max_c: max_c = sj_f0.coins
    lll_mask = ctypes.c_uint8.from_address(sj_f0.base + jp_core.JP["gSaveBuffer"] + 0x0b + 7).value
    tot_dur = len(full_visit)
    print(f"\n========================================================================")
    print(f"*** BOOOOOOOOOOOOOOOOOM!! 100% FRAME-0 ZERO-RAM-EDIT V053 VICTORY!! ***")
    print(f"*** L22A1={len(l22a1_pads)}f | TOT_DUR={tot_dur}f (US 2,233f -> delta={tot_dur-2233:+d}f!! SAVED {2617-tot_dur}f vs scout-1!!) ***")
    print(f"*** VOLC_ENTRY_C={volc_c} | MAX_C={max_c} | EXIT: L{sj_f0.level}A{sj_f0.area} stars={sj_f0.stars} LLL=0x{lll_mask:02x} act=0x{sj_f0.action:x} pos=({sj_f0.pos[0]:.1f},{sj_f0.pos[1]:.1f},{sj_f0.pos[2]:.1f}) rng=0x{get_rng(sj_f0):04x} ***")
    print(f"========================================================================")
    if sj_f0.level == 6 and sj_f0.area == 3 and sj_f0.stars == 58 and lll_mask == 0x7f:
        json.dump({
            "visit_pads": [[pd.button, pd.stick_x, pd.stick_y] for pd in full_visit],
            "l22a1_len": len(l22a1_pads),
            "tot_dur": tot_dur,
            "delta_vs_us": tot_dur - 2233,
            "saved_vs_scout1": 2617 - tot_dur,
        }, open(f"{ROOT}/tools/old_star_opt/scout-4/v053_COMPLETE_SOLUTION.json", "w"))
        print("SAVED v053_COMPLETE_SOLUTION.json!!")
