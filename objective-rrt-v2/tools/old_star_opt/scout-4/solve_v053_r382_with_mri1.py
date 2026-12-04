import os, sys, math, ctypes, json, time
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p53 = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-1/v053_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)
lk336 = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_lock_r336_mri1.json"))
JP_L22A1 = 94659; US_L22A1 = 66235

TGT = 382
us_gen = SM64GameGenerator.from_file(jp_core.US_ROM)
gu = us_gen.create_game(); su = jp_core.FastState(gu, jp_core.US)
for i in range(US_L22A1 + TGT + 1): gu.step_game(pus[i])
t_pos = su.pos; t_yaw = su.yaw; t_fv = su.fvel; t_act = su.action
t_lak = ctypes.c_int16.from_address(su.base + jp_core.US["gLakituState"] + 0x5c).value
print(f"Target US[{TGT}]: pos={tuple(round(v,3) for v in t_pos)} yaw={t_yaw} fv={t_fv:.4f} act={t_act:#x} lak={t_lak} coins={su.coins}")

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_L22A1 + 264): g.step_game(p53[i] if i < JP_L22A1 else pus[US_L22A1 + (i - JP_L22A1)])
# Step r=264..336 from lk336 (kills Mr.I #1!)
for b, sx, sy in lk336["pads"]:
    g.step_game(GamePad(b, sx, sy))
st337 = jp_gen.copy(g)
print(f"At r=336 end: pos={tuple(round(v,2) for v in sj.pos)} yaw={sj.yaw} fv={sj.fvel:.3f} c={sj.coins}")

def s16diff(a, b):
    d = (a - b) & 0xffff
    return d - 65536 if d >= 32768 else d

# Optimize ONLY r=337..382 (46 frames!) so we get:
# 1) mri1_act == 3 (Mr.I #1 stays dead!)
# 2) coins >= 9 at r=382 (grabs obj[5] Red Coin #2 at r=376!)
# 3) dp -> 0.000, dy == 0, dfv == 0.0000, dlak == 0 at US[382]!
N = TGT - 337 + 1
pads = [[pus[US_L22A1 + 337 + i].button, pus[US_L22A1 + 337 + i].stick_x, pus[US_L22A1 + 337 + i].stick_y] for i in range(N)]

def eval_tail(pads):
    jp_gen.copy_to(st337, g); sj.refresh_base()
    mri_dead = False
    for k, (b, sx, sy) in enumerate(pads):
        g.step_game(GamePad(b, sx, sy))
        if k == 4:
            o69 = sj.base + jp_core.JP["gObjectPool"] + 69 * 0x260
            mri_dead = (ctypes.c_int32.from_address(o69 + 0x14c).value == 3)
    p = sj.pos
    dp = math.sqrt((p[0]-t_pos[0])**2 + (p[1]-t_pos[1])**2 + (p[2]-t_pos[2])**2)
    dy = abs(s16diff(sj.yaw, t_yaw))
    dfv = abs(sj.fvel - t_fv)
    lak = ctypes.c_int16.from_address(sj.base + jp_core.JP["gLakituState"] + 0x5c).value
    dlak = abs(s16diff(lak, t_lak))
    act_pen = 0.0 if (sj.action & 0xfff) == (t_act & 0xfff) else 5000.0
    mri_pen = 0.0 if mri_dead else 2000.0
    coin_pen = 0.0 if sj.coins >= 9 else 25.0 * (9 - sj.coins)
    cost = dp + dy * 0.05 + dfv * 10.0 + dlak * 0.05 + act_pen + mri_pen + coin_pen
    return cost, dp, dy, dfv, dlak, sj.coins, mri_dead

best = eval_tail(pads)
print("Init tail:", best)
t0 = time.time()
for step in [20, 10, 5, 2, 1]:
    for rnd in range(6):
        improved = False
        for idx in range(N):
            for ci in (1, 2):
                orig = pads[idx][ci]
                for delta in (step, -step):
                    nv = max(-128, min(127, orig + delta))
                    if nv == orig: continue
                    pads[idx][ci] = nv
                    res = eval_tail(pads)
                    if res[0] < best[0] - 1e-7:
                        best = res; orig = nv; improved = True
                    else:
                        pads[idx][ci] = orig
        if not improved: break
    print(f"step={step:2d} ({time.time()-t0:.1f}s): dp={best[1]:.5f} dy={best[2]} dfv={best[3]:.5f} dlak={best[4]} c={best[5]} mri_dead={best[6]}")

full_264_382 = lk336["pads"] + pads
json.dump({"start_rel": 264, "tgt": 382, "pads": full_264_382, "dp": best[1], "dy": best[2], "dfv": best[3], "dlak": best[4], "c382": best[5]},
          open(f"{ROOT}/tools/old_star_opt/scout-4/v053_lock_r382_mri1_red2.json", "w"))

# Replay full 1360f L22A1 (try both no nudge and r=731 nudge) and check Mr.I #1 blue coin pos at r=493!
for label, nudge731 in [("no_nudge", 0), ("nudge731_+1", 1), ("nudge731_-1", -1)]:
    jp_gen.copy_to(st337, g); sj.refresh_base()
    for b, sx, sy in pads: g.step_game(GamePad(b, sx, sy))
    bc493 = None; c495 = None; c696 = None; c884 = None; c1095 = None
    for r in range(383, 1360):
        o = pus[US_L22A1 + r]
        if r == 731 and nudge731:
            o = GamePad(o.button, o.stick_x + nudge731, o.stick_y)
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
        if r == 495: c495 = (sj.coins, tuple(round(v,1) for v in sj.pos))
        if r == 696: c696 = sj.coins
        if r == 884: c884 = sj.coins
        if r == 1095: c1095 = sj.coins
    print(f"[{label}] L{sj.level}A{sj.area} final_c={sj.coins} pos={tuple(round(v,1) for v in sj.pos)} | c495={c495} bc493={bc493} c696={c696} c884={c884} c1095={c1095}")
