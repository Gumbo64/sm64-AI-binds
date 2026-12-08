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
us_st = {}
for i in range(US_L22A1 + 1180):
    gu.step_game(pus[i])
    r = i - US_L22A1
    if r in (660, 1170):
        us_st[r] = (su.pos, su.yaw, su.fvel, su.action,
                    ctypes.c_int16.from_address(su.base + jp_core.US["gLakituState"] + 0x5c).value, su.coins)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_L22A1 + 624):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
st624 = jp_gen.copy(g)
c623 = sj.coins
print(f"At r=623: c={c623} pos={tuple(round(v,2) for v in sj.pos)}")

# === PATCH D: r=624..660 -> grab obj[182] (+1 coin so c660 >= 37, vs current 36!) AND lock US[660]! ===
t_pos, t_yaw, t_fv, t_act, t_lak, t_c = us_st[660]
print(f"Target US[660]: pos={tuple(round(v,2) for v in t_pos)} yaw={t_yaw} fv={t_fv:.3f} us_c={t_c}")
N_D = 660 - 624 + 1
pads_d = [[base_l22[624 + i].button, base_l22[624 + i].stick_x, base_l22[624 + i].stick_y] for i in range(N_D)]

def eval_d(pads):
    jp_gen.copy_to(st624, g); sj.refresh_base()
    min_d182 = 9999.0
    for k, (b, sx, sy) in enumerate(pads):
        r = 624 + k
        g.step_game(GamePad(b, sx, sy))
        if 635 <= r <= 639:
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
    got_extra = (sj.coins >= t_c)
    c_pen = 0.0 if got_extra else (5.0 * max(0.0, min_d182 - 120.0) + 150.0)
    cost = dp + dy * 0.1 + dfv * 10.0 + dlak * 0.1 + act_pen + c_pen
    return cost, dp, dy, dfv, dlak, sj.coins, got_extra, min_d182

best_d = eval_d(pads_d)
print("Patch D init:", best_d)
t0 = time.time()
for step in [25, 12, 6, 3, 1]:
    for rnd in range(6):
        imp = False
        for idx in range(N_D):
            for ci in (1, 2):
                orig = pads_d[idx][ci]
                for delta in (step, -step):
                    nv = max(-128, min(127, orig + delta))
                    if nv == orig: continue
                    pads_d[idx][ci] = nv
                    res = eval_d(pads_d)
                    if res[0] < best_d[0] - 1e-7:
                        best_d = res; orig = nv; imp = True
                    else:
                        pads_d[idx][ci] = orig
        if not imp: break
    print(f"Patch D step={step:2d} ({time.time()-t0:.1f}s): dp={best_d[1]:.5f} dy={best_d[2]} dfv={best_d[3]:.5f} c={best_d[5]} got={best_d[6]} d182={best_d[7]:.1f}")

# Check full L22A1 replay with Patch D!
jp_gen.copy_to(st624, g); sj.refresh_base()
for b, sx, sy in pads_d: g.step_game(GamePad(b, sx, sy))
mri2_978 = None; bc1090 = None
for r in range(661, 1360):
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
print(f"After Patch D -> r=1359: L{sj.level}A{sj.area} coins={sj.coins} mri2_978={mri2_978} bc1090={bc1090} pos={tuple(round(v,1) for v in sj.pos)}")
json.dump({"start_rel": 624, "tgt": 660, "pads": pads_d, "coins_end": sj.coins, "mri2_978": mri2_978, "bc1090": bc1090},
          open(f"{ROOT}/tools/old_star_opt/scout-4/v053_patch_d.json", "w"))
