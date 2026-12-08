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

# 1. Check ex1=+2f (dp578=0.0155, c642=37!) + scan r=685..782 single-frame stick nudges to fix r=783 lava landing!
START_1 = 512; TGT_1 = 578
for i in range(JP_L22A1 + START_1): g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
st512 = jp_gen.copy(g)
for r in range(START_1, TGT_1 + 1): g.step_game(base_l22[r])
t1_pos = sj.pos; t1_yaw = sj.yaw; t1_fv = sj.fvel; t1_act = sj.action; t1_c = sj.coins
t1_lak = ctypes.c_int16.from_address(sj.base + jp_core.JP["gLakituState"] + 0x5c).value

ex1 = 2; N1 = (TGT_1 + ex1) - START_1 + 1
pads1 = []
for i in range(N1):
    r = START_1 + i; u_idx = min(TGT_1, r - ex1) if r >= 530 else r
    o = base_l22[u_idx]; b = o.button
    if r == 515: b &= ~0x8000
    elif r in (516, 517): b |= 0x8000
    pads1.append([b, o.stick_x, o.stick_y])

def eval1(pads):
    jp_gen.copy_to(st512, g); sj.refresh_base()
    for b, sx, sy in pads: g.step_game(GamePad(b, sx, sy))
    p = sj.pos
    dp = math.sqrt((p[0]-t1_pos[0])**2 + (p[1]-t1_pos[1])**2 + (p[2]-t1_pos[2])**2)
    dy = abs(s16diff(sj.yaw, t1_yaw))
    dfv = abs(sj.fvel - t1_fv)
    lak = ctypes.c_int16.from_address(sj.base + jp_core.JP["gLakituState"] + 0x5c).value
    dlak = abs(s16diff(lak, t1_lak))
    act_pen = 0.0 if (sj.action & 0xfff) == (t1_act & 0xfff) else 5000.0
    c_pen = 0.0 if sj.coins >= t1_c else 500.0 * (t1_c - sj.coins)
    return dp + dy * 0.05 + dfv * 10.0 + dlak * 0.1 + act_pen + c_pen, dp, dy, dfv

best1 = eval1(pads1)
for step in [25, 12, 6, 3, 1]:
    for rnd in range(4):
        imp = False
        for idx in range(N1):
            for ci in (1, 2):
                orig = pads1[idx][ci]
                for delta in (step, -step):
                    nv = max(-128, min(127, orig + delta))
                    if nv == orig: continue
                    pads1[idx][ci] = nv
                    res = eval1(pads1)
                    if res[0] < best1[0] - 1e-6:
                        best1 = res; orig = nv; imp = True
                    else: pads1[idx][ci] = orig
        if not imp: break
print(f"ex1=+2f locked: dp={best1[1]:.5f} dy={best1[2]} dfv={best1[3]:.5f}")

# Step ex1=+2f to r=700 and print WHY it died at c=40 (check r=580..790!)
jp_gen.copy_to(st512, g); sj.refresh_base()
for b, sx, sy in pads1: g.step_game(GamePad(b, sx, sy))
for r in range(TGT_1 + 1, 800):
    g.step_game(base_l22[r])
    if r in (635, 642, 695, 700, 720, 750, 780, 783, 785):
        print(f"  ex1 r={r}: L{sj.level}A{sj.area} c={sj.coins} act={sj.action:#x} pos={tuple(round(v,1) for v in sj.pos)}")
    if r == 700: st700_ex1 = jp_gen.copy(g)

# Scan 1-frame stick nudge in r=700..782 on ex1=+2f!
hits_ex1 = []
for rn in range(700, 783):
    o = base_l22[rn]
    for dsx, dsy in [(1,0),(-1,0),(0,1),(0,-1),(2,0),(-2,0),(0,2),(0,-2)]:
        nx = max(-128, min(127, o.stick_x + dsx)); ny = max(-128, min(127, o.stick_y + dsy))
        if nx == o.stick_x and ny == o.stick_y: continue
        jp_gen.copy_to(st700_ex1, g); sj.refresh_base()
        mri2 = 0
        for r in range(700, 1360):
            p = GamePad(o.button, nx, ny) if r == rn else base_l22[r]
            g.step_game(p)
            if r == 786 and sj.level != 22: break
            if r == 978:
                o28 = sj.base + jp_core.JP["gObjectPool"] + 28 * 0x260
                mri2 = ctypes.c_int32.from_address(o28 + 0x14c).value
        if sj.level == 22 and sj.area == 2:
            hits_ex1.append((sj.coins, mri2, rn, dsx, dsy))
hits_ex1.sort(reverse=True)
print(f"ex1=+2f Volcano hits: {len(hits_ex1)}, top 10:", hits_ex1[:10])
if hits_ex1:
    json.dump({"ex1": 2, "start_rel": START_1, "tgt": TGT_1, "pads": pads1, "top_hits": hits_ex1[:10]},
              open(f"{ROOT}/tools/old_star_opt/scout-4/v053_ex1_volc.json", "w"))
