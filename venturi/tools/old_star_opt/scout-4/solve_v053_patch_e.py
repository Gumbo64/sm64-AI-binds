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

us_gen = SM64GameGenerator.from_file(jp_core.US_ROM)
gu = us_gen.create_game(); su = jp_core.FastState(gu, jp_core.US)
TGT = 1170
for i in range(US_L22A1 + TGT + 1): gu.step_game(pus[i])
t_pos = su.pos; t_yaw = su.yaw; t_fv = su.fvel; t_act = su.action
t_lak = ctypes.c_int16.from_address(su.base + jp_core.US["gLakituState"] + 0x5c).value
print(f"Target US[{TGT}]: pos={tuple(round(v,2) for v in t_pos)} yaw={t_yaw} fv={t_fv:.3f} act={t_act:#x} lak={t_lak}")

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_L22A1 + 1070):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
st1070 = jp_gen.copy(g)
c1069 = sj.coins
o52 = sj.base + jp_core.JP["gObjectPool"] + 52 * 0x260
print(f"At r=1069: c={c1069} red_coins_collected(obj52.f4)={ctypes.c_int32.from_address(o52+0xf4).value}")

# Check US[1070..1170] jump frames so we know where A is pressed on lava!
a_frames = [r for r in range(1070, TGT + 1) if (base_l22[r].button & 0x8000)]
print("US A-frames in 1070..1170:", a_frames)

# Build initial pads for r=1070..1170 (+0f!) with jump shifted from 1089 -> 1086 (grabbing bc88!)
# And allow A-toggle on lava surf frames r=1108..1160 too!
N = TGT - 1070 + 1
pads = []
for i in range(N):
    r = 1070 + i
    o = base_l22[r]
    b = o.button & ~0x8000
    if 1086 <= r <= 1090: b |= 0x8000
    elif r >= 1110 and (o.button & 0x8000): b |= 0x8000
    pads.append([b, o.stick_x, o.stick_y])

def eval_e(pads):
    jp_gen.copy_to(st1070, g); sj.refresh_base()
    for b, sx, sy in pads:
        g.step_game(GamePad(b, sx, sy))
    got_bc = (sj.coins >= c1069 + 5)
    p = sj.pos
    dp = math.sqrt((p[0]-t_pos[0])**2 + (p[1]-t_pos[1])**2 + (p[2]-t_pos[2])**2)
    dy = abs(s16diff(sj.yaw, t_yaw))
    dfv = abs(sj.fvel - t_fv)
    lak = ctypes.c_int16.from_address(sj.base + jp_core.JP["gLakituState"] + 0x5c).value
    dlak = abs(s16diff(lak, t_lak))
    act_pen = 0.0 if (sj.action & 0xfff) == (t_act & 0xfff) else 5000.0
    bc_pen = 0.0 if got_bc else 10000.0
    cost = dp + dy * 0.05 + dfv * 10.0 + dlak * 0.1 + act_pen + bc_pen
    return cost, dp, dy, dfv, dlak, sj.coins, got_bc, sj.action

best = eval_e(pads)
print("Patch E (+0f) init:", best)

# First: check if shifting the 2 lava hops (r=1113, r=1137) or keeping flat surf (no A after 1090!) gets closer to US[1170]!
for hop_mode in ["no_late_A", "shift_late_A_-3", "shift_late_A_+3"]:
    cand = [list(x) for x in pads]
    for i in range(N):
        r = 1070 + i
        if r >= 1100: cand[i][0] &= ~0x8000
        if hop_mode == "shift_late_A_-3" and r in (1110,1111,1112,1134,1135,1136,1158,1159): cand[i][0] |= 0x8000
        if hop_mode == "shift_late_A_+3" and r in (1116,1117,1118,1140,1141,1142,1164,1165): cand[i][0] |= 0x8000
    res = eval_e(cand)
    print(f"  mode={hop_mode:16s}: dp={res[1]:.1f} dy={res[2]} fv_err={res[3]:.1f} got_bc={res[6]} act={res[7]:#x}")
    if res[0] < best[0]:
        best = res; pads = cand

t0 = time.time()
for step in [40, 20, 10, 5, 2, 1]:
    for rnd in range(5):
        imp = False
        for idx in range(N):
            for ci in (1, 2):
                orig = pads[idx][ci]
                for delta in (step, -step):
                    nv = max(-128, min(127, orig + delta))
                    if nv == orig: continue
                    pads[idx][ci] = nv
                    res = eval_e(pads)
                    if res[0] < best[0] - 1e-6:
                        best = res; orig = nv; imp = True
                    else:
                        pads[idx][ci] = orig
        if not imp: break
    print(f"Patch E step={step:2d} ({time.time()-t0:.1f}s): dp={best[1]:.4f} dy={best[2]} dfv={best[3]:.4f} dlak={best[4]} c={best[5]} got_bc={best[6]} act={best[7]:#x}")

# Replay to r=1359!
jp_gen.copy_to(st1070, g); sj.refresh_base()
for b, sx, sy in pads: g.step_game(GamePad(b, sx, sy))
for r in range(TGT + 1, 1360): g.step_game(base_l22[r])
print(f"After Patch E (+0f) -> r=1359: L{sj.level}A{sj.area} coins={sj.coins} pos={tuple(round(v,1) for v in sj.pos)}")
json.dump({"start_rel": 1070, "tgt": TGT, "pads": pads, "dp": best[1], "coins_end": sj.coins},
          open(f"{ROOT}/tools/old_star_opt/scout-4/v053_patch_e.json", "w"))
