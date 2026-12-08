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
for i in range(JP_L22A1 + 590):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
st590 = jp_gen.copy(g)

# Check ground frames in r=590..635
print("=== r=590..635 ground/air ===")
for r in range(590, 636):
    g.step_game(base_l22[r])
    if (sj.action & 0xfff) == 0x446 or r in (605, 610, 615, 620, 635):
        print(f"  r={r}: y={sj.pos[1]:5.1f} act={sj.action:#x} c={sj.coins}")

# Target US[675] (right before Patch B!)
TGT = 675; START_D = 602
us_gen = SM64GameGenerator.from_file(jp_core.US_ROM)
gu = us_gen.create_game(); su = jp_core.FastState(gu, jp_core.US)
for i in range(US_L22A1 + TGT + 1): gu.step_game(pus[i])
t_pos = su.pos; t_yaw = su.yaw; t_fv = su.fvel; t_act = su.action
t_lak = ctypes.c_int16.from_address(su.base + jp_core.US["gLakituState"] + 0x5c).value
t_c = su.coins
print(f"Target US[{TGT}]: pos={tuple(round(v,2) for v in t_pos)} yaw={t_yaw} fv={t_fv:.3f} act={t_act:#x} us_c={t_c}")

jp_gen.copy_to(st590, g); sj.refresh_base()
for r in range(590, START_D): g.step_game(base_l22[r])
st_d = jp_gen.copy(g)

N = TGT - START_D + 1
pads = [[base_l22[START_D + i].button, base_l22[START_D + i].stick_x, base_l22[START_D + i].stick_y] for i in range(N)]

def eval_d(pads):
    jp_gen.copy_to(st_d, g); sj.refresh_base()
    min_d182 = 9999.0
    for k, (b, sx, sy) in enumerate(pads):
        r = START_D + k
        g.step_game(GamePad(b, sx, sy))
        if 634 <= r <= 639:
            o182 = sj.base + jp_core.JP["gObjectPool"] + 182 * 0x260
            if ctypes.c_uint16.from_address(o182 + 0x74).value:
                ox = ctypes.c_float.from_address(o182 + 0xa0).value
                oy = ctypes.c_float.from_address(o182 + 0xa4).value
                oz = ctypes.c_float.from_address(o182 + 0xa8).value
                d = math.sqrt((sj.pos[0]-ox)**2 + (sj.pos[1]-oy)**2 + (sj.pos[2]-oz)**2)
                if d < min_d182: min_d182 = d
    p = sj.pos
    dp = math.sqrt((p[0]-t_pos[0])**2 + (p[1]-t_pos[1])**2 + (p[2]-t_pos[2])**2)
    dy = abs(s16diff(sj.yaw, t_yaw))
    dfv = abs(sj.fvel - t_fv)
    lak = ctypes.c_int16.from_address(sj.base + jp_core.JP["gLakituState"] + 0x5c).value
    dlak = abs(s16diff(lak, t_lak))
    act_pen = 0.0 if (sj.action & 0xfff) == (t_act & 0xfff) else 5000.0
    got = (sj.coins >= t_c)
    c_pen = 0.0 if got else (8.0 * max(0.0, min_d182 - 110.0) + 300.0)
    cost = dp + dy * 0.05 + dfv * 10.0 + dlak * 0.1 + act_pen + c_pen
    return cost, dp, dy, dfv, dlak, sj.coins, got, min_d182

best = eval_d(pads)
print("Init:", best)
t0 = time.time()
for step in [30, 15, 7, 3, 1]:
    for rnd in range(5):
        imp = False
        for idx in range(N):
            for ci in (1, 2):
                orig = pads[idx][ci]
                for delta in (step, -step):
                    nv = max(-128, min(127, orig + delta))
                    if nv == orig: continue
                    pads[idx][ci] = nv
                    res = eval_d(pads)
                    if res[0] < best[0] - 1e-6:
                        best = res; orig = nv; imp = True
                    else:
                        pads[idx][ci] = orig
        if not imp: break
    print(f"step={step:2d} ({time.time()-t0:.1f}s): dp={best[1]:.5f} dy={best[2]} dfv={best[3]:.5f} c={best[5]} got={best[6]} d182={best[7]:.1f}")

# Test full replay to Volcano!
jp_gen.copy_to(st_d, g); sj.refresh_base()
for b, sx, sy in pads: g.step_game(GamePad(b, sx, sy))
mri2_978 = 0; bc1090 = None
for r in range(TGT + 1, 1360):
    g.step_game(base_l22[r])
    if r == 978:
        o28 = sj.base + jp_core.JP["gObjectPool"] + 28 * 0x260
        mri2_978 = ctypes.c_int32.from_address(o28 + 0x14c).value
    if r == 1090:
        pool = sj.base + jp_core.JP["gObjectPool"]
        for i in range(240):
            bo = pool + i * 0x260
            if not ctypes.c_uint16.from_address(bo + 0x74).value: continue
            if not (ctypes.c_uint32.from_address(bo + 0x130).value & 0x10): continue
            ox = ctypes.c_float.from_address(bo + 0xa0).value
            oy = ctypes.c_float.from_address(bo + 0xa4).value
            oz = ctypes.c_float.from_address(bo + 0xa8).value
            if abs(ox - 6673) < 600 and abs(oz + 3060) < 600:
                bc1090 = (i, round(ox,1), round(oy,1), round(oz,1))
print(f"FINAL REPLAY -> r=1359: L{sj.level}A{sj.area} coins={sj.coins} mri2_978={mri2_978} bc1090={bc1090} pos={tuple(round(v,1) for v in sj.pos)}")
json.dump({"start_rel": START_D, "tgt": TGT, "pads": pads, "dp": best[1], "coins_end": sj.coins, "mri2_978": mri2_978, "bc1090": bc1090},
          open(f"{ROOT}/tools/old_star_opt/scout-4/v053_patch_d_ground.json", "w"))
