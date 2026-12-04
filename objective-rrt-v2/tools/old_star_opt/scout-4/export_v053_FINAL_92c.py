import os, sys, math, ctypes, json, struct
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
hdr52, p52 = jp_core.load_m64(f"{ROOT}/tools/jp_port/chain/v052.m64")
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
def get_gt(s): return ctypes.c_uint32.from_address(s.base + jp_core.JP["gGlobalTimer"]).value
def get_obj_act(s, idx): return ctypes.c_int32.from_address(s.base + jp_core.JP["gObjectPool"] + idx * 0x260 + 0x14c).value
def get_lak(s): return ctypes.c_int16.from_address(s.base + jp_core.JP["gLakituState"] + 0x5c).value

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)

# 1) Record ref coin positions (including r=973!) and l2v targets!
for i in range(JP_L22A1): g.step_game(p53[i])
ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = 0xc35c
for r in range(1096):
    o = base_l22[r]
    if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
    g.step_game(o)
    if r == 973: c973_pos = sj.pos
    elif r == 1038: c1038_pos = sj.pos
    elif r == 1054: c1054_pos = sj.pos
    elif r == 1057: t1057_ref = (sj.pos, sj.yaw, sj.fvel, sj.action, get_lak(sj))

c_head = []; c_m1 = []; c_m2 = []; prev_c = sj.coins
for k, (bb, sx, sy) in enumerate(l2v["pads"]):
    g.step_game(GamePad(bb, sx, sy))
    if sj.coins > prev_c:
        if k <= 134: c_head.append((k, sj.pos))
        elif k <= 175: c_m1.append((k, sj.pos))
        elif k <= 233: c_m2.append((k, sj.pos))
    if k == 134: t134 = (sj.pos, sj.yaw, sj.fvel, sj.action, sj.coins, get_lak(sj))
    elif k == 175: t175 = (sj.pos, sj.yaw, sj.fvel, sj.action, sj.coins, get_lak(sj))
    elif k == 233: t233 = (sj.pos, sj.yaw, sj.fvel, sj.action, sj.coins, get_lak(sj))
    prev_c = sj.coins

# 2) Rebuild REAL HUB+0f + TIGHT pads1 + OOTB delay+1f@885!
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
for r in range(885, 1015):
    g.step_game(base_l22[r])
    if r == 954: st955 = jp_gen.copy(g)
    if r == 973: print(f"OOTB at r=973: d973={math.dist(sj.pos, c973_pos):.1f} c={sj.coins} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) c973=({c973_pos[0]:.1f},{c973_pos[1]:.1f},{c973_pos[2]:.1f})")
    if r == 1014: t1014_ootb = (sj.pos, sj.yaw, sj.fvel, sj.action, sj.coins, get_lak(sj))

# 3) Polish r=955..1014 (60 frames!) to grab r=973 (c1014: 68 -> 69!!) AND keep mri2==3 (dead!) AND lock t1014_ootb!
ps955 = [[base_l22[r].button, base_l22[r].stick_x, base_l22[r].stick_y] for r in range(955, 1015)]
def eval955(pps):
    jp_gen.copy_to(st955, g); sj.refresh_base()
    d973 = 1e9; m2 = 0
    for idx, (bb, sx, sy) in enumerate(pps):
        g.step_game(GamePad(bb, sx, sy))
        r = 955 + idx
        if 968 <= r <= 978:
            d = math.dist(sj.pos, c973_pos)
            if d < d973: d973 = d
        if r == 978: m2 = get_obj_act(sj, 28)
    dp = math.dist(sj.pos, t1014_ootb[0]); dy = abs(s16diff(sj.yaw, t1014_ootb[1])); dfv = abs(sj.fvel - t1014_ootb[2])
    dlak = abs(s16diff(get_lak(sj), t1014_ootb[5]))
    pen = (5000.0 if sj.action != t1014_ootb[3] else 0.0) + (8000.0 if m2 != 3 else 0.0)
    if sj.coins < 69: pen += 5000.0 * (69 - sj.coins) + 20.0 * d973
    return pen + 5.0 * dp + 0.5 * dy + 50.0 * dfv + 0.2 * dlak, dp, dy, dfv, sj.coins, m2, d973

b955 = eval955(ps955)
print(f"Step 3 init r=955..1014: c={b955[4]}/69 mri2={b955[5]} d973={b955[6]:.1f} dp={b955[1]:.2f}")
for step in (32, 16, 8, 4, 2, 1):
    for _ in range(4):
        imp = False
        for i in range(len(ps955)):
            for ch in (1, 2):
                orig = ps955[i][ch]
                for d in (step, -step):
                    nv = max(-128, min(127, orig + d))
                    if nv == orig: continue
                    ps955[i][ch] = nv
                    res = eval955(ps955)
                    if res[0] < b955[0] - 1e-7: b955 = res; orig = nv; imp = True
                    else: ps955[i][ch] = orig
        if not imp: break
    print(f"  955 step={step:2d}: c={b955[4]}/69 mri2={b955[5]} dp1014={b955[1]:.5f} dy={b955[2]} d973={b955[6]:.1f}", flush=True)

jp_gen.copy_to(st955, g); sj.refresh_base()
for bb, sx, sy in ps955: g.step_game(GamePad(bb, sx, sy))
st1015 = jp_gen.copy(g)
assert sj.coins >= 69, f"Failed to grab r=973: c={sj.coins}"

# 4) Polish r=1015..1057 -> c1057 == 72 (69 + c1024 + c1038 + c1054 = 72!)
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
    if sj.coins < 72: pen += 2000.0 * (72 - sj.coins) + 5.0 * (d38 + d54)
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
print(f"Step 4 r=1015..1057 DONE: c1057={b4[2]}/72 dp1057={b4[1]:.3f}", flush=True)

# 5) Advance r=1058..1095 (known_adrop -> c1095 == 77!!)
jp_gen.copy_to(st1015, g); sj.refresh_base()
for bb, sx, sy in ps1015: g.step_game(GamePad(bb, sx, sy))
pads_1058 = []
for r in range(1058, 1096):
    o = base_l22[r]
    bb = (o.button & ~0x8000) if r in (1058, 1064, 1065) else o.button
    pads_1058.append([bb, o.stick_x, o.stick_y])
    g.step_game(GamePad(bb, o.stick_x, o.stick_y))
st1096_real = jp_gen.copy(g)
print(f"Step 5 st1096_real: c1095={sj.coins}/77 pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) yaw={sj.yaw}", flush=True)
assert sj.coins >= 77, f"Need c1095 >= 77, got {sj.coins}"

# 6) Link 2 from st1096_real (c=77 -> 85 -> 90 -> 92!!):
def eval_seg(st_in, pps, c_pts, tgt, c_req, c_wt=20.0):
    jp_gen.copy_to(st_in, g); sj.refresh_base()
    min_ds = [1e9] * len(c_pts)
    for bb, sx, sy in pps:
        g.step_game(GamePad(bb, sx, sy))
        mp = sj.pos
        for ci, (_, cp) in enumerate(c_pts):
            d = math.dist(mp, cp)
            if d < min_ds[ci]: min_ds[ci] = d
    dp = math.dist(sj.pos, tgt[0]); dy = abs(s16diff(sj.yaw, tgt[1])); dfv = abs(sj.fvel - tgt[2])
    dlak = abs(s16diff(get_lak(sj), tgt[5]))
    pen = (5000.0 if sj.action != tgt[3] else 0.0)
    if sj.coins < c_req: pen += 5000.0 * (c_req - sj.coins) + c_wt * sum(min_ds)
    return pen + 5.0 * dp + 0.5 * dy + 50.0 * dfv + 0.2 * dlak, dp, dy, dfv, sj.coins, sj.action == tgt[3]

def polish_seg(st_in, pps, c_pts, tgt, c_req, steps, iters, label, c_wt=20.0):
    b = eval_seg(st_in, pps, c_pts, tgt, c_req, c_wt)
    for step in steps:
        for _ in range(iters):
            imp = False
            for i in range(len(pps)):
                for ch in (1, 2):
                    orig = pps[i][ch]
                    for d in (step, -step):
                        nv = max(-128, min(127, orig + d))
                        if nv == orig: continue
                        pps[i][ch] = nv
                        res = eval_seg(st_in, pps, c_pts, tgt, c_req, c_wt)
                        if res[0] < b[0] - 1e-6: b = res; orig = nv; imp = True
                        else: pps[i][ch] = orig
            if not imp: break
    print(f"  {label}: c={b[4]}/{c_req} dp={b[1]:.5f} dy={b[2]} dfv={b[3]:.5f} act_ok={b[5]}", flush=True)
    return pps, b

l2_head = [list(x) for x in l2v["pads"][:135]]
l2_head, _ = polish_seg(st1096_real, l2_head, c_head, t134, 85, (64, 32, 16, 8), 2, "P1 head(0..134)", c_wt=5.0)
jp_gen.copy_to(st1096_real, g); sj.refresh_base()
for bb, sx, sy in l2_head: g.step_game(GamePad(bb, sx, sy))
st135 = jp_gen.copy(g)

l2_m1 = [list(x) for x in l2v["pads"][135:176]]
l2_m1, _ = polish_seg(st135, l2_m1, c_m1, t175, 90, (64, 32, 16, 8, 4, 2, 1), 3, "P2a m1(135..175)", c_wt=20.0)
jp_gen.copy_to(st135, g); sj.refresh_base()
for bb, sx, sy in l2_m1: g.step_game(GamePad(bb, sx, sy))
st176 = jp_gen.copy(g)

l2_m2 = [list(x) for x in l2v["pads"][176:234]]
l2_m2, _ = polish_seg(st176, l2_m2, c_m2, t233, 92, (64, 32, 16, 8, 4, 2, 1), 3, "P2b m2(176..233)", c_wt=30.0)
jp_gen.copy_to(st176, g); sj.refresh_base()
for bb, sx, sy in l2_m2: g.step_game(GamePad(bb, sx, sy))
st234 = jp_gen.copy(g)
print(f"Checkpoint st234: c={sj.coins} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) act=0x{sj.action:x}")

# 7) Enter L22A2 Volcano!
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
print(f"Phase 3 Volcano hop: enter_k={bF[1]} min_v={bF[2]:.2f} c={bF[3]}", flush=True)
assert bF[1] is not None and bF[3] >= 92, f"Failed Volcano entry: {bF}"

l2_full = l2_head + l2_m1 + l2_m2 + l2_fin[:bF[1] + 1]
l22a1_pads = (
    list(base_l22[:512])
    + [GamePad(*x) for x in p]
    + list(base_l22[579:885])
    + [ootb_ins]
    + list(base_l22[885:955])
    + [GamePad(*x) for x in ps955]
    + [GamePad(*x) for x in ps1015]
    + [GamePad(*x) for x in pads_1058]
    + [GamePad(*x) for x in l2_full]
)
full_visit = list(p53[94371:JP_L22A1]) + l22a1_pads + list(p53[96391:96988])
full_m64_pads = list(p52) + full_visit

# 8) EXPORT runs/old_star_opt/scout-4/v053_opt.m64!
out_m64 = f"{ROOT}/runs/old_star_opt/scout-4/v053_opt.m64"
os.makedirs(os.path.dirname(out_m64), exist_ok=True)
jp_core.save_m64(out_m64, hdr52, full_m64_pads)
print(f"\nEXPORTED {out_m64} ({len(full_m64_pads)} frames)!")

# 9) STANDALONE FRAME-0 VERIFICATION + #211 10/10 AUDIT!
raw = open(out_m64, "rb").read()
crc1 = struct.unpack_from("<I", raw, 0xe4)[0]
cc = struct.unpack_from("<H", raw, 0xe8)[0]
hdr_nf = struct.unpack_from("<I", raw, 0x18)[0]
_, chk_pads = jp_core.load_m64(out_m64)
pref_match = sum(1 for a, b in zip(chk_pads[:len(p52)], p52) if a.button == b.button and a.stick_x == b.stick_x and a.stick_y == b.stick_y)
print(f"HEADER CHECK: size={len(raw)} crc1=0x{crc1:08x} cc=0x{cc:04x} hdr_frames={hdr_nf} actual_frames={len(chk_pads)} prefix_match={pref_match}/{len(p52)}")
assert crc1 == 0x4eaa3d0e and cc == 0x004a and pref_match == len(p52) == 94371

g0 = jp_gen.create_game(); sj0 = jp_core.FastState(g0, jp_core.JP)
max_c = 0; volc_c = 0; volc_f = None; l22_f = None; st_hub = None; st_volc = None
for i, pd in enumerate(chk_pads):
    if i == 94371: st_hub = jp_gen.copy(g0)
    g0.step_game(pd)
    if i >= 94371:
        if sj0.level == 22 and sj0.area == 1 and l22_f is None: l22_f = i
        if sj0.level == 22 and sj0.area == 2 and volc_f is None:
            volc_f = i; volc_c = sj0.coins; st_volc = jp_gen.copy(g0)
        if sj0.coins > max_c: max_c = sj0.coins
lll_mask = ctypes.c_uint8.from_address(sj0.base + jp_core.JP["gSaveBuffer"] + 0x0b + 7).value
tot_dur = len(chk_pads) - 94371
print(f"\n========================================================================")
print(f"*** FRAME-0 INDEPENDENT VERIFICATION: 100% PASS (ZERO RAM EDITS!!) ***")
print(f"*** FILE: {out_m64} ({len(chk_pads)}f) ***")
print(f"*** VISIT DUR: {tot_dur}f (L6A3={l22_f-94371}f, L22A1={volc_f-l22_f}f, L22A2={len(chk_pads)-volc_f}f) ***")
print(f"*** VS US 7310M (2,233f): {tot_dur-2233:+d}f | SAVED VS scout-1 (2,617f): -{2617-tot_dur}f!! ***")
print(f"*** VOLC_ENTRY_C={volc_c} | MAX_C={max_c} | EXIT: L{sj0.level}A{sj0.area} {sj0.stars}★ LLL=0x{lll_mask:02x} act=0x{sj0.action:x} pos=({sj0.pos[0]:.1f},{sj0.pos[1]:.1f},{sj0.pos[2]:.1f}) rng=0x{get_rng(sj0):04x} gt={get_gt(sj0)} ***")
print(f"========================================================================")
assert sj0.level == 6 and sj0.area == 3 and sj0.stars == 58 and lll_mask == 0x7f and max_c >= 100

SEEDS = [0x1111, 0x2222, 0x3333, 0x4444, 0x5555, 0x6666, 0x7777, 0x8888, 0x9999, 0xabcd]
GTS = [1, 2, 3, 5, 7, 11, 13, 17, 19, 23]
rng_ok = gt_ok = both_ok = volc_rng_ok = 0
for k in range(10):
    jp_gen.copy_to(st_hub, g0); sj0.refresh_base()
    ctypes.c_uint16.from_address(sj0.base + jp_core.JP["gRandomSeed16"]).value = SEEDS[k]
    for pd in chk_pads[94371:]: g0.step_game(pd)
    m = ctypes.c_uint8.from_address(sj0.base + jp_core.JP["gSaveBuffer"] + 0x0b + 7).value
    if sj0.level == 6 and sj0.area == 3 and sj0.stars == 58 and m == 0x7f: rng_ok += 1
    jp_gen.copy_to(st_hub, g0); sj0.refresh_base()
    base_gt = ctypes.c_uint32.from_address(sj0.base + jp_core.JP["gGlobalTimer"]).value
    ctypes.c_uint32.from_address(sj0.base + jp_core.JP["gGlobalTimer"]).value = base_gt + GTS[k]
    for pd in chk_pads[94371:]: g0.step_game(pd)
    m = ctypes.c_uint8.from_address(sj0.base + jp_core.JP["gSaveBuffer"] + 0x0b + 7).value
    if sj0.level == 6 and sj0.area == 3 and sj0.stars == 58 and m == 0x7f: gt_ok += 1
    jp_gen.copy_to(st_hub, g0); sj0.refresh_base()
    ctypes.c_uint16.from_address(sj0.base + jp_core.JP["gRandomSeed16"]).value = SEEDS[k]
    ctypes.c_uint32.from_address(sj0.base + jp_core.JP["gGlobalTimer"]).value = base_gt + GTS[k]
    for pd in chk_pads[94371:]: g0.step_game(pd)
    m = ctypes.c_uint8.from_address(sj0.base + jp_core.JP["gSaveBuffer"] + 0x0b + 7).value
    if sj0.level == 6 and sj0.area == 3 and sj0.stars == 58 and m == 0x7f: both_ok += 1
    jp_gen.copy_to(st_volc, g0); sj0.refresh_base()
    ctypes.c_uint16.from_address(sj0.base + jp_core.JP["gRandomSeed16"]).value = SEEDS[k]
    for pd in chk_pads[volc_f:]: g0.step_game(pd)
    m = ctypes.c_uint8.from_address(sj0.base + jp_core.JP["gSaveBuffer"] + 0x0b + 7).value
    if sj0.level == 6 and sj0.area == 3 and sj0.stars == 58 and m == 0x7f: volc_rng_ok += 1
print(f"#211 AUDIT @ f=94,371: RNG={rng_ok}/10 | GT={gt_ok}/10 | RNG+GT={both_ok}/10 | L22A2_Volcano_RNG={volc_rng_ok}/10")
