import os, sys, math, ctypes, json, time
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p53 = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-1/v053_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)
lk = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_lock_r382_e0.json"))
JP_L22A1 = 94659; US_L22A1 = 66235

# Target US state at r=303 (and also check r=304, 305)
TGT = 303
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

def eval_pads(pads):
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
    cost = dp + dy * 0.02 + dfv * 5.0 + dlak * 0.05 + act_pen + y_pen
    return cost, dp, dy, dfv, dlak, sj.action, p

# Initialize from lk["pads"][:TGT-264+1] (r=264..303)
N = TGT - 264 + 1
pads = [list(x) for x in lk["pads"][:N]]
# Ensure buttons match US non-A buttons except keep A on lk's jump frames (r=277..281)
for i in range(N):
    u_b = pus[US_L22A1 + 264 + i].button
    pads[i][0] = (u_b & ~0x8000) | (pads[i][0] & 0x8000)

best = eval_pads(pads)
print(f"Init: cost={best[0]:.2f} dp={best[1]:.2f} dy={best[2]} dfv={best[3]:.3f} dlak={best[4]} act={best[5]:#x}")

# Also try steering outward/east on r=282..294 as a warm start if init is far!
t0 = time.time()
for step in [40, 20, 10, 5, 2, 1]:
    for rnd in range(6):
        improved = False
        # Optimize r=264..303 (indices 0..N-1)
        for idx in range(N):
            for ci in (1, 2):
                orig = pads[idx][ci]
                for delta in (step, -step):
                    nv = max(-128, min(127, orig + delta))
                    if nv == orig: continue
                    pads[idx][ci] = nv
                    res = eval_pads(pads)
                    if res[0] < best[0] - 1e-6:
                        best = res; orig = nv; improved = True
                    else:
                        pads[idx][ci] = orig
        if not improved:
            break
    print(f"step={step:2d} ({time.time()-t0:.1f}s): cost={best[0]:.4f} dp={best[1]:.4f} dy={best[2]} dfv={best[3]:.4f} dlak={best[4]} act={best[5]:#x}")

# Fine polish pass on stick + button A toggle on jump edges
for step in [3, 2, 1]:
    for rnd in range(4):
        improved = False
        for idx in range(N):
            for ci in (1, 2):
                orig = pads[idx][ci]
                for delta in (step, -step):
                    nv = max(-128, min(127, orig + delta))
                    if nv == orig: continue
                    pads[idx][ci] = nv
                    res = eval_pads(pads)
                    if res[0] < best[0] - 1e-6:
                        best = res; orig = nv; improved = True
                    else:
                        pads[idx][ci] = orig
        if not improved: break
print(f"FINAL ({time.time()-t0:.1f}s): cost={best[0]:.4f} dp={best[1]:.4f} dy={best[2]} dfv={best[3]:.4f} dlak={best[4]} act={best[5]:#x}")

# Save and test full 1360-frame L22A1 replay!!
out_path = f"{ROOT}/tools/old_star_opt/scout-4/v053_lock_r303_e0.json"
json.dump({"start_rel": 264, "tgt": TGT, "pads": pads, "dp": best[1], "dy": best[2], "dfv": best[3], "dlak": best[4]}, open(out_path, "w"))

# Replay full L22A1 (check both without and with r=731 nudge)
jp_gen.copy_to(st264, g); sj.refresh_base()
for i in range(264, 1360):
    if i <= TGT:
        b, sx, sy = pads[i - 264]
        g.step_game(GamePad(b, sx, sy))
    else:
        g.step_game(pus[US_L22A1 + i])
    if i in (304, 338, 377, 495, 695, 783, 882, 973, 1092, 1359):
        o69 = sj.base + jp_core.JP["gObjectPool"] + 69 * 0x260
        mri1 = ctypes.c_int32.from_address(o69 + 0x14c).value
        print(f"  r={i:4d}: L{sj.level}A{sj.area} c={sj.coins:2d} mri1_act={mri1} act={sj.action:#x} pos={tuple(round(v,1) for v in sj.pos)}")
