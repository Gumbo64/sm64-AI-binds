import os, sys, math, ctypes, json, time
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p53 = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-1/v053_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)
lk = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_lock_r382_mri1_red2.json"))
pab = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_patch_a2b.json"))
JP_L22A1 = 94659; US_L22A1 = 66235

def s16diff(a, b):
    d = (a - b) & 0xffff
    return d - 65536 if d >= 32768 else d

base_l22 = []
for r in range(1360):
    if 264 <= r <= 382: base_l22.append(GamePad(*lk["pads"][r - 264]))
    elif 685 <= r <= 708: base_l22.append(GamePad(*pab["pads_b"][r - 685]))
    else: base_l22.append(pus[US_L22A1 + r])

START_M = 930; TGT = 985
us_gen = SM64GameGenerator.from_file(jp_core.US_ROM)
gu = us_gen.create_game(); su = jp_core.FastState(gu, jp_core.US)
for i in range(US_L22A1 + TGT + 1): gu.step_game(pus[i])
t_pos = su.pos; t_yaw = su.yaw; t_fv = su.fvel; t_act = su.action
t_lak = ctypes.c_int16.from_address(su.base + jp_core.US["gLakituState"] + 0x5c).value
t_c = su.coins
print(f"Target US[{TGT}]: pos={tuple(round(v,2) for v in t_pos)} yaw={t_yaw} fv={t_fv:.3f} us_c={t_c}")

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_L22A1 + START_M):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
st930 = jp_gen.copy(g)
c929 = sj.coins
print(f"At r=929: c={c929} pos={tuple(round(v,2) for v in sj.pos)}")

# Optimize r=930..985 (+0f!) to:
# 1) Keep ALL 8 ring coins collected (c985 >= c929 + 8!)
# 2) Kill Mr.I #2 by r <= 973 (so Blue Coin spawns >= 2 frames earlier -> y ~ 400..448 right at Mario's height at r=1092!)
# 3) Lock onto US[985] at dp < 0.01u, dy = 0, dfv = 0.0000, dlak = 0!
N = TGT - START_M + 1
pads = [[base_l22[START_M + i].button, base_l22[START_M + i].stick_x, base_l22[START_M + i].stick_y] for i in range(N)]

def eval_m(pads):
    jp_gen.copy_to(st930, g); sj.refresh_base()
    kill_r = 999
    for k, (b, sx, sy) in enumerate(pads):
        r = START_M + k
        g.step_game(GamePad(b, sx, sy))
        if kill_r == 999 and r >= 960:
            o28 = sj.base + jp_core.JP["gObjectPool"] + 28 * 0x260
            if ctypes.c_int32.from_address(o28 + 0x14c).value == 3:
                kill_r = r
    p = sj.pos
    dp = math.sqrt((p[0]-t_pos[0])**2 + (p[1]-t_pos[1])**2 + (p[2]-t_pos[2])**2)
    dy = abs(s16diff(sj.yaw, t_yaw))
    dfv = abs(sj.fvel - t_fv)
    lak = ctypes.c_int16.from_address(sj.base + jp_core.JP["gLakituState"] + 0x5c).value
    dlak = abs(s16diff(lak, t_lak))
    act_pen = 0.0 if (sj.action & 0xfff) == (t_act & 0xfff) else 5000.0
    c_pen = 0.0 if sj.coins >= c929 + 8 else 500.0 * (c929 + 8 - sj.coins)
    k_pen = 0.0 if kill_r <= 972 else 100.0 * (kill_r - 972)
    return dp + dy * 0.05 + dfv * 10.0 + dlak * 0.1 + act_pen + c_pen + k_pen, dp, dy, dfv, dlak, sj.coins, kill_r

best = eval_m(pads)
print("Init:", best)
t0 = time.time()
for step in [25, 12, 6, 3, 1]:
    for rnd in range(5):
        imp = False
        for idx in range(N):
            for ci in (1, 2):
                orig = pads[idx][ci]
                for delta in (step, -step):
                    nv = max(-128, min(127, orig + delta))
                    if nv == orig: continue
                    pads[idx][ci] = nv
                    res = eval_m(pads)
                    if res[0] < best[0] - 1e-6:
                        best = res; orig = nv; imp = True
                    else:
                        pads[idx][ci] = orig
        if not imp: break
    print(f"step={step:2d} ({time.time()-t0:.1f}s): dp={best[1]:.5f} dy={best[2]} dfv={best[3]:.5f} c={best[5]} kill_r={best[6]}")

# Replay to Volcano and check Mr.I #2 Blue Coin at r=1088..1094 AND scan 100 LFSR steps at r=495 to see how often >=92c hits!!
jp_gen.copy_to(st930, g); sj.refresh_base()
for b, sx, sy in pads: g.step_game(GamePad(b, sx, sy))
for r in range(TGT + 1, 1360):
    g.step_game(base_l22[r])
    if r in (1088, 1090, 1092, 1094):
        pool = sj.base + jp_core.JP["gObjectPool"]
        bcs = []
        for i in range(240):
            bo = pool + i * 0x260
            if not ctypes.c_uint16.from_address(bo + 0x74).value: continue
            if not (ctypes.c_uint32.from_address(bo + 0x130).value & 0x10): continue
            ox = ctypes.c_float.from_address(bo + 0xa0).value
            oy = ctypes.c_float.from_address(bo + 0xa4).value
            oz = ctypes.c_float.from_address(bo + 0xa8).value
            if abs(ox - 6673) < 600 and abs(oz + 3060) < 600:
                bcs.append((i, round(ox,1), round(oy,1), round(oz,1)))
        print(f"  r={r}: c={sj.coins} Mario={tuple(round(v,1) for v in sj.pos)} bc={bcs}")
print(f"FINAL REPLAY -> r=1359: L{sj.level}A{sj.area} coins={sj.coins} pos={tuple(round(v,1) for v in sj.pos)}")
json.dump({"start_rel": START_M, "tgt": TGT, "pads": pads, "dp": best[1], "kill_r": best[6], "coins_end": sj.coins},
          open(f"{ROOT}/tools/old_star_opt/scout-4/v053_mri2_early.json", "w"))
