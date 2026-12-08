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

# === CHECK A: Why did ex1=+2f (task-2395) get c=38 at r_us=684 & c=80 at Volcano? Polish Step 1 to dy=0, dfv=0.000! ===
for i in range(JP_L22A1 + 579):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
    if i == JP_L22A1 + 511: st512 = jp_gen.copy(g)
t1_pos = sj.pos; t1_yaw = sj.yaw; t1_fv = sj.fvel; t1_act = sj.action; t1_c = sj.coins
t1_lak = ctypes.c_int16.from_address(sj.base + jp_core.JP["gLakituState"] + 0x5c).value

h1 = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_half1_87c_e2.json"))
pads1 = [list(x) for x in h1["pads1"]]
N1 = len(pads1)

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
    return dp + dy * 0.25 + dfv * 50.0 + dlak * 0.2 + act_pen + c_pen, dp, dy, dfv

best1 = eval1(pads1)
for step in [10, 5, 2, 1]:
    for rnd in range(5):
        imp = False
        for idx in range(N1):
            for ci in (1, 2):
                orig = pads1[idx][ci]
                for delta in (step, -step):
                    nv = max(-128, min(127, orig + delta))
                    if nv == orig: continue
                    pads1[idx][ci] = nv
                    res = eval1(pads1)
                    if res[0] < best1[0] - 1e-7:
                        best1 = res; orig = nv; imp = True
                    else: pads1[idx][ci] = orig
        if not imp: break
print(f"CHECK A: ex1=+2f tight polish: dp={best1[1]:.5f} dy={best1[2]} dfv={best1[3]:.5f}")

# Trace ex1=+2f from r_us=579..1359 to see exact coin diffs vs base_l22!
jp_gen.copy_to(st512, g); sj.refresh_base()
for b, sx, sy in pads1: g.step_game(GamePad(b, sx, sy))
for r in range(579, 1360):
    g.step_game(base_l22[r])
    if r in (635, 642, 665, 684, 695, 708, 785, 885, 978, 1095, 1359):
        o28 = sj.base + jp_core.JP["gObjectPool"] + 28 * 0x260
        m2 = ctypes.c_int32.from_address(o28 + 0x14c).value
        print(f"  r_us={r:4d}: L{sj.level}A{sj.area} c={sj.coins:2d} act={sj.action:#x} mri2={m2} pos={tuple(round(v,1) for v in sj.pos)}")

# === CHECK B: Test ex2=+10f exact lock onto JP[1182] (AFTER y=307 bullies!) from st1096! ===
# First check why ex2=+10f (dp1160=0.00252) ended at (1100.9, 154.0, -73.0)!
print("\n=== CHECK B: WHAT HAPPENS IF YOU ENTER JP[1160] EXACTLY AT +10f? ===")
# We can test by starting at exact JP[1160] pos/yaw/fv/act/lak... wait: let's just replay task-2364's ex2=+10f!
# Actually even simpler: compare r=1161..1359 on base_l22 when we just shift bully/platform timing? No, let's check our task-2364 ex2=+10f directly!
g2 = jp_gen.create_game(); sj2 = jp_core.FastState(g2, jp_core.JP)
for i in range(JP_L22A1 + 1161): g2.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
t2_pos = sj2.pos; t2_yaw = sj2.yaw; t2_fv = sj2.fvel; t2_act = sj2.action
# Check where obj[83] (sinking platform at 2816, y, 512) and obj[77] (tilting bridge) are at r=1245..1315!
for r in range(1161, 1360):
    g2.step_game(base_l22[r])
    if r in (1178, 1185, 1213, 1242, 1245, 1255, 1275, 1300, 1315, 1335):
        print(f"  base r={r:4d}: c={sj2.coins:2d} act={sj2.action:#x} pos={tuple(round(v,1) for v in sj2.pos)}")
