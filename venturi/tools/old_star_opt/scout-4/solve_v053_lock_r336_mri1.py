import os, sys, math, ctypes, json, time
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p53 = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-1/v053_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)
lk = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_lock_r382_e0.json"))
JP_L22A1 = 94659; US_L22A1 = 66235

# Target US state at r=338 (right when Mr.I #1 enters act=3!) or r=322 (mid-circle with act=2)!
# Let's optimize to TGT=336 (right as Mario leaves Mr.I #1 platform!) so we have 56 full frames to align dp, dy, dfv AND kill Mr.I #1!
TGT = 336
us_gen = SM64GameGenerator.from_file(jp_core.US_ROM)
gu = us_gen.create_game(); su = jp_core.FastState(gu, jp_core.US)
for i in range(US_L22A1 + TGT + 1): gu.step_game(pus[i])
t_pos = su.pos; t_yaw = su.yaw; t_fv = su.fvel; t_act = su.action
t_lak = ctypes.c_int16.from_address(su.base + jp_core.US["gLakituState"] + 0x5c).value
print(f"Target US[{TGT}]: pos={tuple(round(v,2) for v in t_pos)} yaw={t_yaw} fv={t_fv:.3f} act={t_act:#x} lak={t_lak}")

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_L22A1 + 264): g.step_game(p53[i] if i < JP_L22A1 else pus[US_L22A1 + (i - JP_L22A1)])
st264 = jp_gen.copy(g)

def s16diff(a, b):
    d = (a - b) & 0xffff
    return d - 65536 if d >= 32768 else d

def eval_pads(pads, mri_weight=500.0):
    jp_gen.copy_to(st264, g); sj.refresh_base()
    mri_max_act = 0; mri_max_f108 = 0
    for k, (b, sx, sy) in enumerate(pads):
        g.step_game(GamePad(b, sx, sy))
        if k >= 35:
            o69 = sj.base + jp_core.JP["gObjectPool"] + 69 * 0x260
            ma = ctypes.c_int32.from_address(o69 + 0x14c).value
            if ma > mri_max_act: mri_max_act = ma
            if ma == 2:
                f108 = ctypes.c_int32.from_address(o69 + 0x108).value
                if f108 > mri_max_f108: mri_max_f108 = f108
    # Step 4 more US frames to check if Mr.I #1 enters act=3!
    for r_ext in range(TGT + 1, TGT + 6):
        g.step_game(pus[US_L22A1 + r_ext])
        o69 = sj.base + jp_core.JP["gObjectPool"] + 69 * 0x260
        ma = ctypes.c_int32.from_address(o69 + 0x14c).value
        if ma > mri_max_act: mri_max_act = ma
    # Re-eval exact state at TGT (cheaper: capture before ext!)
    jp_gen.copy_to(st264, g); sj.refresh_base()
    for b, sx, sy in pads:
        g.step_game(GamePad(b, sx, sy))
    p = sj.pos
    dp = math.sqrt((p[0]-t_pos[0])**2 + (p[1]-t_pos[1])**2 + (p[2]-t_pos[2])**2)
    dy = abs(s16diff(sj.yaw, t_yaw))
    dfv = abs(sj.fvel - t_fv)
    lak = ctypes.c_int16.from_address(sj.base + jp_core.JP["gLakituState"] + 0x5c).value
    dlak = abs(s16diff(lak, t_lak))
    act_pen = 0.0 if (sj.action & 0xfff) == (t_act & 0xfff) else 5000.0
    y_pen = 2000.0 if abs(p[1] - t_pos[1]) > 5.0 else 0.0
    mri_pen = 0.0 if mri_max_act >= 3 else (mri_weight * (3 - mri_max_act) - mri_max_f108 * 2.0)
    cost = dp + dy * 0.05 + dfv * 10.0 + dlak * 0.05 + act_pen + y_pen + mri_pen
    return cost, dp, dy, dfv, dlak, sj.action, mri_max_act, mri_max_f108

# Better: single-pass eval_pads (don't run twice!)
def eval_fast(pads, mri_weight=500.0):
    jp_gen.copy_to(st264, g); sj.refresh_base()
    mri_max_act = 0; mri_max_f108 = 0
    for k, (b, sx, sy) in enumerate(pads):
        g.step_game(GamePad(b, sx, sy))
        if k >= 35:
            o69 = sj.base + jp_core.JP["gObjectPool"] + 69 * 0x260
            ma = ctypes.c_int32.from_address(o69 + 0x14c).value
            if ma > mri_max_act: mri_max_act = ma
    p = sj.pos; yw = sj.yaw; fv = sj.fvel; act = sj.action
    lak = ctypes.c_int16.from_address(sj.base + jp_core.JP["gLakituState"] + 0x5c).value
    # Step 5 US frames to verify Mr.I #1 enters act=3!
    for r_ext in range(TGT + 1, TGT + 6):
        g.step_game(pus[US_L22A1 + r_ext])
        o69 = sj.base + jp_core.JP["gObjectPool"] + 69 * 0x260
        ma = ctypes.c_int32.from_address(o69 + 0x14c).value
        if ma > mri_max_act: mri_max_act = ma
        if ma == 2:
            f108 = ctypes.c_int32.from_address(o69 + 0x108).value
            if f108 > mri_max_f108: mri_max_f108 = f108
    dp = math.sqrt((p[0]-t_pos[0])**2 + (p[1]-t_pos[1])**2 + (p[2]-t_pos[2])**2)
    dy = abs(s16diff(yw, t_yaw))
    dfv = abs(fv - t_fv)
    dlak = abs(s16diff(lak, t_lak))
    act_pen = 0.0 if (act & 0xfff) == (t_act & 0xfff) else 5000.0
    y_pen = 2000.0 if abs(p[1] - t_pos[1]) > 5.0 else 0.0
    mri_pen = 0.0 if mri_max_act >= 3 else (mri_weight * (3 - mri_max_act) - mri_max_f108 * 1.5)
    cost = dp + dy * 0.05 + dfv * 10.0 + dlak * 0.05 + act_pen + y_pen + mri_pen
    return cost, dp, dy, dfv, dlak, act, mri_max_act, mri_max_f108

# Initialize: take r=264..303 from r303 solver (which ALREADY triggers mri1_act=2 at r=304!!) + US pads for r=304..336!
# Wait: also try lk["pads"][:N] and pick the better start!
lk303 = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_lock_r303_e0.json"))
N = TGT - 264 + 1
cand1 = [list(x) for x in lk["pads"][:N]]
cand2 = [list(x) for x in lk303["pads"]] + [[pus[US_L22A1 + r].button, pus[US_L22A1 + r].stick_x, pus[US_L22A1 + r].stick_y] for r in range(304, TGT + 1)]
for c in (cand1, cand2):
    for i in range(N):
        u_b = pus[US_L22A1 + 264 + i].button
        c[i][0] = (u_b & ~0x8000) | (c[i][0] & 0x8000)

r1 = eval_fast(cand1); r2 = eval_fast(cand2)
print("Start lk382:", r1)
print("Start lk303+US:", r2)
pads = cand2 if r2[0] < r1[0] else cand1
best = eval_fast(pads)

t0 = time.time()
for step in [40, 20, 10, 5, 2, 1]:
    for rnd in range(5):
        improved = False
        for idx in range(N):
            for ci in (1, 2):
                orig = pads[idx][ci]
                for delta in (step, -step):
                    nv = max(-128, min(127, orig + delta))
                    if nv == orig: continue
                    pads[idx][ci] = nv
                    res = eval_fast(pads)
                    if res[0] < best[0] - 1e-6:
                        best = res; orig = nv; improved = True
                    else:
                        pads[idx][ci] = orig
        if not improved: break
    print(f"step={step:2d} ({time.time()-t0:.1f}s): cost={best[0]:.4f} dp={best[1]:.4f} dy={best[2]} dfv={best[3]:.4f} dlak={best[4]} mri_act={best[6]} f108={best[7]}")

# Extra fine polish once mri_act == 3!
for step in [2, 1]:
    for rnd in range(4):
        improved = False
        for idx in range(N):
            for ci in (1, 2):
                orig = pads[idx][ci]
                for delta in (step, -step):
                    nv = max(-128, min(127, orig + delta))
                    if nv == orig: continue
                    pads[idx][ci] = nv
                    res = eval_fast(pads)
                    if res[0] < best[0] - 1e-6:
                        best = res; orig = nv; improved = True
                    else:
                        pads[idx][ci] = orig
        if not improved: break
print(f"FINAL ({time.time()-t0:.1f}s): dp={best[1]:.4f} dy={best[2]} dfv={best[3]:.4f} dlak={best[4]} mri_act={best[6]}")

json.dump({"start_rel": 264, "tgt": TGT, "pads": pads, "dp": best[1], "dy": best[2], "dfv": best[3], "dlak": best[4], "mri_act": best[6]},
          open(f"{ROOT}/tools/old_star_opt/scout-4/v053_lock_r336_mri1.json", "w"))

# Replay full 1360f L22A1!
jp_gen.copy_to(st264, g); sj.refresh_base()
for i in range(264, 1360):
    if i <= TGT:
        b, sx, sy = pads[i - 264]
        g.step_game(GamePad(b, sx, sy))
    else:
        g.step_game(pus[US_L22A1 + i])
    if i in (338, 377, 495, 695, 783, 882, 973, 1092, 1359):
        o69 = sj.base + jp_core.JP["gObjectPool"] + 69 * 0x260
        mri1 = ctypes.c_int32.from_address(o69 + 0x14c).value
        print(f"  r={i:4d}: L{sj.level}A{sj.area} c={sj.coins:2d} mri1={mri1} act={sj.action:#x} pos={tuple(round(v,1) for v in sj.pos)}")
