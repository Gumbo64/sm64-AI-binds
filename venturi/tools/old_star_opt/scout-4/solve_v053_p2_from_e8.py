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

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)

# === PART 2 FIRST: Reproduce task-2327 ex2=8 (dp=81.53), then append +1/+2f to crush dp -> 0.000u -> 91c VOLCANO!! ===
TGT_2 = 1160
for i in range(JP_L22A1 + TGT_2 + 1):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
t2_pos = sj.pos; t2_yaw = sj.yaw; t2_fv = sj.fvel; t2_act = sj.action
t2_lak = ctypes.c_int16.from_address(sj.base + jp_core.JP["gLakituState"] + 0x5c).value

g2 = jp_gen.create_game(); sj2 = jp_core.FastState(g2, jp_core.JP)
for i in range(JP_L22A1 + 1096):
    if i < JP_L22A1: g2.step_game(p53[i])
    else:
        r = i - JP_L22A1; o = base_l22[r]
        if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
        g2.step_game(o)
st1096 = jp_gen.copy(g2)

def eval2(pads):
    jp_gen.copy_to(st1096, g2); sj2.refresh_base()
    for b, sx, sy in pads: g2.step_game(GamePad(b, sx, sy))
    p = sj2.pos
    dp = math.sqrt((p[0]-t2_pos[0])**2 + (p[1]-t2_pos[1])**2 + (p[2]-t2_pos[2])**2)
    dy = abs(s16diff(sj2.yaw, t2_yaw))
    dfv = abs(sj2.fvel - t2_fv)
    lak = ctypes.c_int16.from_address(sj2.base + jp_core.JP["gLakituState"] + 0x5c).value
    dlak = abs(s16diff(lak, t2_lak))
    act_pen = 0.0 if (sj2.action & 0xfff) == (t2_act & 0xfff) else 5000.0
    y_pen = 2000.0 if abs(p[1] - 307.0) > 5.0 else 0.0
    return dp + dy * 0.05 + dfv * 10.0 + dlak * 0.1 + act_pen + y_pen, dp, dy, dfv, dlak, p

# Step 2a: Exact task-2327 ex2=8 (rh1=1119, rh2=1145)
ex2 = 8
N8 = (TGT_2 + ex2) - 1096 + 1
pads8 = []
for i in range(N8):
    r = 1096 + i
    u_idx = max(1096, min(TGT_2, r - ex2))
    o = base_l22[u_idx]
    b = o.button & ~0x8000
    if 1119 <= r <= 1125: b |= 0x8000
    elif 1145 <= r <= 1152: b |= 0x8000
    pads8.append([b, o.stick_x, o.stick_y])

best8 = eval2(pads8)
for step in [25, 12, 6, 3, 1]:
    for rnd in range(4):
        imp = False
        for idx in range(N8):
            for ci in (1, 2):
                orig = pads8[idx][ci]
                for delta in (step, -step):
                    nv = max(-128, min(127, orig + delta))
                    if nv == orig: continue
                    pads8[idx][ci] = nv
                    res = eval2(pads8)
                    if res[0] < best8[0] - 1e-6:
                        best8 = res; orig = nv; imp = True
                    else:
                        pads8[idx][ci] = orig
        if not imp: break
print(f"Step 2a (ex2=+8f): dp={best8[1]:.3f} dy={best8[2]} dfv={best8[3]:.4f} pos={tuple(round(v,1) for v in best8[5])} vs tgt={tuple(round(v,1) for v in t2_pos)}")

# Step 2b: Warm-start ex2=+9f and +10f DIRECTLY from pads8 + [0, sx, sy]!!
for add_f in [1, 2]:
    pads_ext = [list(x) for x in pads8] + [[0, pads8[-1][1], pads8[-1][2]] for _ in range(add_f)]
    N_ext = len(pads_ext)
    best_e = eval2(pads_ext)
    print(f"  Warm ex2=+{8+add_f}f from pads8: dp={best_e[1]:.3f} dy={best_e[2]} dfv={best_e[3]:.4f}")
    for step in [20, 10, 5, 2, 1]:
        for rnd in range(5):
            imp = False
            for idx in range(max(0, N_ext - 35), N_ext):
                for ci in (1, 2):
                    orig = pads_ext[idx][ci]
                    for delta in (step, -step):
                        nv = max(-128, min(127, orig + delta))
                        if nv == orig: continue
                        pads_ext[idx][ci] = nv
                        res = eval2(pads_ext)
                        if res[0] < best_e[0] - 1e-6:
                            best_e = res; orig = nv; imp = True
                        else:
                            pads_ext[idx][ci] = orig
            if not imp: break
    # Replay to Volcano!
    jp_gen.copy_to(st1096, g2); sj2.refresh_base()
    for b, sx, sy in pads_ext: g2.step_game(GamePad(b, sx, sy))
    for r in range(TGT_2 + 1, 1360): g2.step_game(base_l22[r])
    print(f"  => ex2=+{8+add_f}f LOCKED: dp={best_e[1]:.5f} dy={best_e[2]} dfv={best_e[3]:.5f} dlak={best_e[4]} | Volcano: L{sj2.level}A{sj2.area} coins={sj2.coins} pos={tuple(round(v,1) for v in sj2.pos)}")
    if sj2.level == 22 and sj2.area == 2 and sj2.coins >= 91:
        print(f"  *** BOOM!! +{8+add_f}f 91-COIN VOLCANO ENTRY 100% LOCKED!! ***")
        json.dump({"extra": 8 + add_f, "start_rel": 1096, "tgt": TGT_2, "pads": pads_ext, "dp": best_e[1], "coins_end": sj2.coins},
                  open(f"{ROOT}/tools/old_star_opt/scout-4/v053_p2_91c_e{8+add_f}.json", "w"))
        break
