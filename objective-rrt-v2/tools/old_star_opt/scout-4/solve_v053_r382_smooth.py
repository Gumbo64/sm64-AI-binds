import os, sys, math, ctypes, json, time
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p53 = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-1/v053_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)
lk336 = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_lock_r336_mri1.json"))
JP_L22A1 = 94659; US_L22A1 = 66235

TGT = 382; START_OPT = 320
us_gen = SM64GameGenerator.from_file(jp_core.US_ROM)
gu = us_gen.create_game(); su = jp_core.FastState(gu, jp_core.US)
for i in range(US_L22A1 + TGT + 1): gu.step_game(pus[i])
t_pos = su.pos; t_yaw = su.yaw; t_fv = su.fvel; t_act = su.action
t_lak = ctypes.c_int16.from_address(su.base + jp_core.US["gLakituState"] + 0x5c).value

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_L22A1 + 264): g.step_game(p53[i] if i < JP_L22A1 else pus[US_L22A1 + (i - JP_L22A1)])
# Step r=264..319 from lk336
for r in range(264, START_OPT):
    b, sx, sy = lk336["pads"][r - 264]
    g.step_game(GamePad(b, sx, sy))
st320 = jp_gen.copy(g)

def s16diff(a, b):
    d = (a - b) & 0xffff
    return d - 65536 if d >= 32768 else d

# Build initial pads for r=320..382 (63 frames)
N = TGT - START_OPT + 1
pads = []
for r in range(START_OPT, TGT + 1):
    if r <= 336:
        pads.append(list(lk336["pads"][r - 264]))
    else:
        o = pus[US_L22A1 + r]
        pads.append([o.button, o.stick_x, o.stick_y])

def eval_seg(pads, dy_w=0.05):
    jp_gen.copy_to(st320, g); sj.refresh_base()
    mri_dead = False; d_red2 = 9999.0
    for k, (b, sx, sy) in enumerate(pads):
        r = START_OPT + k
        g.step_game(GamePad(b, sx, sy))
        if r == 341:
            o69 = sj.base + jp_core.JP["gObjectPool"] + 69 * 0x260
            mri_dead = (ctypes.c_int32.from_address(o69 + 0x14c).value == 3)
        if 374 <= r <= 378:
            d = math.hypot(sj.pos[0] + 5100.0, sj.pos[2] - 1750.0)
            if d < d_red2: d_red2 = d
    p = sj.pos
    dp = math.sqrt((p[0]-t_pos[0])**2 + (p[1]-t_pos[1])**2 + (p[2]-t_pos[2])**2)
    dy = abs(s16diff(sj.yaw, t_yaw))
    dfv = abs(sj.fvel - t_fv)
    lak = ctypes.c_int16.from_address(sj.base + jp_core.JP["gLakituState"] + 0x5c).value
    dlak = abs(s16diff(lak, t_lak))
    act_pen = 0.0 if (sj.action & 0xfff) == (t_act & 0xfff) else 5000.0
    mri_pen = 0.0 if mri_dead else 2000.0
    red_pen = 0.0 if sj.coins >= 9 else (1.5 * max(0.0, d_red2 - 134.0) + 5.0)
    cost = dp + dy * dy_w + dfv * 10.0 + dlak * 0.1 + act_pen + mri_pen + red_pen
    return cost, dp, dy, dfv, dlak, sj.coins, mri_dead, d_red2

best = eval_seg(pads)
print("Init:", best)
t0 = time.time()
for step in [20, 10, 5, 2, 1]:
    for rnd in range(5):
        improved = False
        for idx in range(N):
            for ci in (1, 2):
                orig = pads[idx][ci]
                for delta in (step, -step):
                    nv = max(-128, min(127, orig + delta))
                    if nv == orig: continue
                    pads[idx][ci] = nv
                    res = eval_seg(pads)
                    if res[0] < best[0] - 1e-7:
                        best = res; orig = nv; improved = True
                    else:
                        pads[idx][ci] = orig
        if not improved: break
    print(f"step={step:2d} ({time.time()-t0:.1f}s): dp={best[1]:.5f} dy={best[2]} dfv={best[3]:.5f} dlak={best[4]} c={best[5]} mri={best[6]} dr2={best[7]:.1f}")

# Polish pass with tighter dy weight
best = eval_seg(pads, dy_w=0.2)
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
                    res = eval_seg(pads, dy_w=0.2)
                    if res[0] < best[0] - 1e-7:
                        best = res; orig = nv; improved = True
                    else:
                        pads[idx][ci] = orig
        if not improved: break
print(f"FINAL ({time.time()-t0:.1f}s): dp={best[1]:.5f} dy={best[2]} dfv={best[3]:.5f} dlak={best[4]} c={best[5]} mri={best[6]}")

full_264_382 = lk336["pads"][:START_OPT - 264] + pads
json.dump({"start_rel": 264, "tgt": 382, "pads": full_264_382, "dp": best[1], "dy": best[2], "dfv": best[3], "dlak": best[4], "c382": best[5]},
          open(f"{ROOT}/tools/old_star_opt/scout-4/v053_lock_r382_mri1_red2.json", "w"))

# Replay full L22A1 (check no nudge and r=731 nudge ±1..2)!
for n731 in [0, 1, -1, 2]:
    jp_gen.copy_to(st320, g); sj.refresh_base()
    for b, sx, sy in pads: g.step_game(GamePad(b, sx, sy))
    bc493 = None; c495 = None; c696 = None; c884 = None; c1095 = None
    for r in range(383, 1360):
        o = pus[US_L22A1 + r]
        if r == 731 and n731:
            o = GamePad(o.button, o.stick_x + n731, o.stick_y)
        g.step_game(o)
        if r == 493:
            pool = sj.base + jp_core.JP["gObjectPool"]
            for i in range(240):
                ob = pool + i * 0x260
                if not ctypes.c_uint16.from_address(ob + 0x74).value: continue
                if not (ctypes.c_uint32.from_address(ob + 0x130).value & 0x10): continue
                ox = ctypes.c_float.from_address(ob + 0xa0).value
                oy = ctypes.c_float.from_address(ob + 0xa4).value
                oz = ctypes.c_float.from_address(ob + 0xa8).value
                if abs(ox + 3199) < 500 and abs(oz - 3456) < 500:
                    bc493 = (i, round(ox,1), round(oy,1), round(oz,1))
        if r == 495: c495 = sj.coins
        if r == 696: c696 = sj.coins
        if r == 884: c884 = sj.coins
        if r == 1095: c1095 = sj.coins
    print(f"[n731={n731:+d}] L{sj.level}A{sj.area} final_c={sj.coins} pos={tuple(round(v,1) for v in sj.pos)} | c495={c495} bc493={bc493} c696={c696} c884={c884} c1095={c1095}")
