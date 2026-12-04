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

# Targets at JP[578] and JP[708]
targets = {}
for i in range(JP_L22A1 + 709):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
    r = i - JP_L22A1
    if r == 511: st512 = jp_gen.copy(g)
    if r in (578, 708):
        targets[r] = (sj.pos, sj.yaw, sj.fvel, sj.action, sj.coins,
                      ctypes.c_int16.from_address(sj.base + jp_core.JP["gLakituState"] + 0x5c).value)

# 1. Solve ex1=+2f on r=512..578 -> JP[578] (keeping c642=37!)
START_1 = 512; TGT_1 = 578; ex1 = 2
t1_pos, t1_yaw, t1_fv, t1_act, t1_c, t1_lak = targets[578]
N1 = (TGT_1 + ex1) - START_1 + 1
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
print(f"Step 1 (r=512..580 -> JP[578]): dp={best1[1]:.5f} dy={best1[2]} dfv={best1[3]:.5f}")

# Step to r_us=685!
jp_gen.copy_to(st512, g); sj.refresh_base()
for b, sx, sy in pads1: g.step_game(GamePad(b, sx, sy))
for r in range(TGT_1 + 1, 685): g.step_game(base_l22[r])
st685_1 = jp_gen.copy(g)
print(f"At r_us=684: c={sj.coins} (vs base 38!) pos={tuple(round(v,2) for v in sj.pos)} act={sj.action:#x}")

# 2. Re-polish Patch B (r_us=685..708 -> JP[708]) so we cross r=697 bridge cleanly AND grab obj[37] (c >= 41!)!
t2_pos, t2_yaw, t2_fv, t2_act, t2_c, t2_lak = targets[708]
N2 = 708 - 685 + 1
pads2 = [[base_l22[685 + i].button, base_l22[685 + i].stick_x, base_l22[685 + i].stick_y] for i in range(N2)]

def eval2(pads):
    jp_gen.copy_to(st685_1, g); sj.refresh_base()
    for b, sx, sy in pads: g.step_game(GamePad(b, sx, sy))
    p = sj.pos
    dp = math.sqrt((p[0]-t2_pos[0])**2 + (p[1]-t2_pos[1])**2 + (p[2]-t2_pos[2])**2)
    dy = abs(s16diff(sj.yaw, t2_yaw))
    dfv = abs(sj.fvel - t2_fv)
    lak = ctypes.c_int16.from_address(sj.base + jp_core.JP["gLakituState"] + 0x5c).value
    dlak = abs(s16diff(lak, t2_lak))
    act_pen = 0.0 if (sj.action & 0xfff) == (t2_act & 0xfff) else 5000.0
    c_pen = 0.0 if sj.coins >= t2_c + 1 else 200.0 * ((t2_c + 1) - sj.coins)
    return dp + dy * 0.1 + dfv * 10.0 + dlak * 0.1 + act_pen + c_pen, dp, dy, dfv, sj.coins, sj.action

best2 = eval2(pads2)
for step in [25, 12, 6, 3, 1]:
    for rnd in range(5):
        imp = False
        for idx in range(N2):
            for ci in (1, 2):
                orig = pads2[idx][ci]
                for delta in (step, -step):
                    nv = max(-128, min(127, orig + delta))
                    if nv == orig: continue
                    pads2[idx][ci] = nv
                    res = eval2(pads2)
                    if res[0] < best2[0] - 1e-6:
                        best2 = res; orig = nv; imp = True
                    else: pads2[idx][ci] = orig
        if not imp: break
print(f"Step 2 (Patch B -> JP[708]): dp={best2[1]:.5f} dy={best2[2]} dfv={best2[3]:.5f} c={best2[4]}/{t2_c+1} act={best2[5]:#x}")

# Step to r_us=709 and replay + scan r=709..782 for clean Volcano entry!
jp_gen.copy_to(st685_1, g); sj.refresh_base()
for b, sx, sy in pads2: g.step_game(GamePad(b, sx, sy))
st709_1 = jp_gen.copy(g)

# Check direct replay first
mri2 = 0; bc1092 = None
for r in range(709, 1360):
    g.step_game(base_l22[r])
    if r == 978:
        o28 = sj.base + jp_core.JP["gObjectPool"] + 28 * 0x260
        mri2 = ctypes.c_int32.from_address(o28 + 0x14c).value
    if r == 1092 and mri2 == 3:
        pool = sj.base + jp_core.JP["gObjectPool"]
        for i in range(240):
            bo = pool + i * 0x260
            if not ctypes.c_uint16.from_address(bo + 0x74).value: continue
            if not (ctypes.c_uint32.from_address(bo + 0x130).value & 0x10): continue
            ox = ctypes.c_float.from_address(bo + 0xa0).value; oy = ctypes.c_float.from_address(bo + 0xa4).value; oz = ctypes.c_float.from_address(bo + 0xa8).value
            if abs(ox - 6673) < 600 and abs(oz + 3060) < 600:
                bc1092 = (round(ox,1), round(oy,1), round(oz,1))
print(f"Direct replay -> L{sj.level}A{sj.area} coins={sj.coins} mri2={mri2} bc1092={bc1092} pos={tuple(round(v,1) for v in sj.pos)}")

# Also scan 1-frame nudges in r=709..782!
hits = []
for rn in range(709, 783):
    o = base_l22[rn]
    for dsx, dsy in [(1,0),(-1,0),(0,1),(0,-1),(2,0),(-2,0),(0,2),(0,-2)]:
        nx = max(-128, min(127, o.stick_x + dsx)); ny = max(-128, min(127, o.stick_y + dsy))
        if nx == o.stick_x and ny == o.stick_y: continue
        jp_gen.copy_to(st709_1, g); sj.refresh_base()
        m2 = 0
        for r in range(709, 1360):
            p = GamePad(o.button, nx, ny) if r == rn else base_l22[r]
            g.step_game(p)
            if r == 785 and sj.level != 22: break
            if r == 978:
                o28 = sj.base + jp_core.JP["gObjectPool"] + 28 * 0x260
                m2 = ctypes.c_int32.from_address(o28 + 0x14c).value
        if sj.level == 22 and sj.area == 2:
            hits.append((sj.coins, m2, rn, dsx, dsy))
hits.sort(reverse=True)
print(f"Nudge scan hits: {len(hits)}, top 10:", hits[:10])
if hits or (sj.level == 22 and sj.area == 2 and sj.coins >= 87):
    json.dump({"ex1": 2, "pads1": pads1, "pads2": pads2, "hits": hits[:10]},
              open(f"{ROOT}/tools/old_star_opt/scout-4/v053_half1_87c_e2.json", "w"))
