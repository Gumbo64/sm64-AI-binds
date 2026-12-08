import os, sys, math, ctypes, json
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p53 = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-1/v053_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)
lk = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_lock_r382_mri1_red2.json"))
pab = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_patch_a2b.json"))
h1 = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_half1_87c_e2.json"))
l2v = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_link2_92c_VOLCANO.json"))
JP_L22A1 = 94659; US_L22A1 = 66235

base_l22 = []
for r in range(1360):
    if 264 <= r <= 382: base_l22.append(GamePad(*lk["pads"][r - 264]))
    elif 685 <= r <= 708: base_l22.append(GamePad(*pab["pads_b"][r - 685]))
    else: base_l22.append(pus[US_L22A1 + r])

def s16diff(a, b):
    d = (a - b) & 0xffff
    return d - 65536 if d >= 32768 else d

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)

def get_rng(): return ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value
def get_obj_act(idx): return ctypes.c_int32.from_address(sj.base + jp_core.JP["gObjectPool"] + idx * 0x260 + 0x14c).value
def get_lak(): return ctypes.c_int16.from_address(sj.base + jp_core.JP["gLakituState"] + 0x5c).value

# Get st512 and target JP[578], plus base_l22 reference positions at r=642..1095
for i in range(JP_L22A1 + 1096):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
    r = i - JP_L22A1
    if r == 511: st512 = jp_gen.copy(g)
    elif r == 578: t1 = (sj.pos, sj.yaw, sj.fvel, sj.action, sj.coins, get_lak())

# Reproduce task-2777's exact pads1 (step=[12,6,3,2,1])!
pads1 = [list(x) for x in h1["pads1"]]
N1 = len(pads1)

def eval1(pads, req_rng=None, dp_w=1.0):
    jp_gen.copy_to(st512, g); sj.refresh_base()
    for b, sx, sy in pads: g.step_game(GamePad(b, sx, sy))
    dp = math.dist(sj.pos, t1[0]); dy = abs(s16diff(sj.yaw, t1[1])); dfv = abs(sj.fvel - t1[2])
    dlak = abs(s16diff(get_lak(), t1[5]))
    rg = get_rng()
    pen = (5000.0 if (sj.action & 0xfff) != (t1[3] & 0xfff) else 0.0) + (5000.0 if sj.coins < t1[4] else 0.0)
    if req_rng is not None and rg != req_rng: pen += 50000.0
    return dp * dp_w + dy * 0.25 + dfv * 50.0 + dlak * 0.2 + pen, dp, dy, dfv, sj.coins, rg

best = eval1(pads1)
for step in (12, 6, 3, 2, 1):
    for _ in range(5):
        imp = False
        for idx in range(N1):
            for ci in (1, 2):
                orig = pads1[idx][ci]
                for delta in (step, -step):
                    nv = max(-128, min(127, orig + delta))
                    if nv == orig: continue
                    pads1[idx][ci] = nv
                    res = eval1(pads1)
                    if res[0] < best[0] - 1e-6: best = res; orig = nv; imp = True
                    else: pads1[idx][ci] = orig
        if not imp: break

win_rng = best[5]
print(f"Task-2777 pads1: dp={best[1]:.5f} dy={best[2]} dfv={best[3]:.5f} c={best[4]} win_rng=0x{win_rng:04x}")

# Trace where 1 coin was missed and where r=1095 landed BEFORE tightening dp!
jp_gen.copy_to(st512, g); sj.refresh_base()
for b, sx, sy in pads1: g.step_game(GamePad(b, sx, sy))
for r in range(579, 1096):
    o = base_l22[r]
    if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
    g.step_game(o)
    if r in (642, 684, 695, 708, 785, 885, 978, 1050, 1090, 1095):
        print(f"  before tighten r_us={r:4d}: c={sj.coins:2d} mri2={get_obj_act(28)} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})")

# Now tighten dp -> 0.0005u KEEPING EXACT win_rng!!
best2 = eval1(pads1, req_rng=win_rng, dp_w=10.0)
for step in (16, 8, 4, 2, 1):
    for _ in range(5):
        imp = False
        for idx in range(N1):
            for ci in (1, 2):
                orig = pads1[idx][ci]
                for delta in (step, -step):
                    nv = max(-128, min(127, orig + delta))
                    if nv == orig: continue
                    pads1[idx][ci] = nv
                    res = eval1(pads1, req_rng=win_rng, dp_w=10.0)
                    if res[0] < best2[0] - 1e-7: best2 = res; orig = nv; imp = True
                    else: pads1[idx][ci] = orig
        if not imp: break
print(f"\nTIGHTENED pads1 (exact win_rng=0x{win_rng:04x}): dp={best2[1]:.5f} dy={best2[2]} dfv={best2[3]:.5f} c={best2[4]}")

# Trace r_us=579..1095 AND full l2v["pads"] INTO L22A2 VOLCANO!!
jp_gen.copy_to(st512, g); sj.refresh_base()
for b, sx, sy in pads1: g.step_game(GamePad(b, sx, sy))
for r in range(579, 1096):
    o = base_l22[r]
    if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
    g.step_game(o)
    if r in (642, 684, 695, 708, 785, 885, 978, 1050, 1090, 1095):
        print(f"  TIGHT r_us={r:4d}: c={sj.coins:2d} mri2={get_obj_act(28)} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) yaw={sj.yaw} fv={sj.fvel:.2f}")
st1096_e2 = jp_gen.copy(g)

for k, (b, sx, sy) in enumerate(l2v["pads"]):
    g.step_game(GamePad(b, sx, sy))
    if k in (30, 60, 74, 100, 130, 180, len(l2v["pads"]) - 1):
        print(f"  L2V k={k:3d}: L{sj.level}A{sj.area} c={sj.coins:2d} act=0x{sj.action:8x} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})")

# Save pads1 regardless so we have it on disk!
json.dump({"ex1": 2, "r_start": 512, "r_end_us": 578, "pads1": pads1, "dp": best2[1], "dy": best2[2], "dfv": best2[3], "win_rng": win_rng},
          open(f"{ROOT}/tools/old_star_opt/scout-4/v053_link1_e2_tight.json", "w"))
if sj.level == 22 and sj.area == 2 and sj.coins >= 92:
    print(f"\n*** BOOOOOOOOOOOOM!! DIRECT 92-COIN L22A2 VOLCANO AT +28f TOTAL!! ***")
