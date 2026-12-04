import os, sys, math, ctypes, json, time
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p53 = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-1/v053_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)
lk = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_lock_r382_mri1_red2.json"))
JP_L22A1 = 94659; US_L22A1 = 66235

def s16diff(a, b):
    d = (a - b) & 0xffff
    return d - 65536 if d >= 32768 else d

us_gen = SM64GameGenerator.from_file(jp_core.US_ROM)
gu = us_gen.create_game(); su = jp_core.FastState(gu, jp_core.US)
us_states = {}
for i in range(US_L22A1 + 1140):
    gu.step_game(pus[i])
    r = i - US_L22A1
    if r in (415, 708, 1130):
        us_states[r] = (su.pos, su.yaw, su.fvel, su.action,
                        ctypes.c_int16.from_address(su.base + jp_core.US["gLakituState"] + 0x5c).value, su.coins)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_L22A1 + 383):
    if i < JP_L22A1: g.step_game(p53[i])
    else:
        r = i - JP_L22A1
        g.step_game(GamePad(*lk["pads"][r - 264]) if r >= 264 else pus[US_L22A1 + r])
st383 = jp_gen.copy(g)

# === STEP 1: Patch A2 (r=383..415) -> grab obj[1] RED (-5100,220,250) so c415 >= 17 (US=15!) AND lock US[415]! ===
t_pos, t_yaw, t_fv, t_act, t_lak, t_c = us_states[415]
print(f"Target US[415]: pos={tuple(round(v,2) for v in t_pos)} yaw={t_yaw} fv={t_fv:.3f} us_c={t_c}")
N_A = 415 - 383 + 1
pads_a = [[pus[US_L22A1 + 383 + i].button, pus[US_L22A1 + 383 + i].stick_x, pus[US_L22A1 + 383 + i].stick_y] for i in range(N_A)]

def eval_a(pads):
    jp_gen.copy_to(st383, g); sj.refresh_base()
    d_obj1 = 9999.0
    for k, (b, sx, sy) in enumerate(pads):
        r = 383 + k
        g.step_game(GamePad(b, sx, sy))
        if 395 <= r <= 400:
            d = math.hypot(sj.pos[0] + 5100.0, sj.pos[2] - 250.0)
            if d < d_obj1: d_obj1 = d
    p = sj.pos
    dp = math.sqrt((p[0]-t_pos[0])**2 + (p[1]-t_pos[1])**2 + (p[2]-t_pos[2])**2)
    dy = abs(s16diff(sj.yaw, t_yaw))
    dfv = abs(sj.fvel - t_fv)
    lak = ctypes.c_int16.from_address(sj.base + jp_core.JP["gLakituState"] + 0x5c).value
    dlak = abs(s16diff(lak, t_lak))
    act_pen = 0.0 if (sj.action & 0xfff) == (t_act & 0xfff) else 5000.0
    got1 = (sj.coins >= t_c + 2)
    c_pen = 0.0 if got1 else (1.5 * max(0.0, d_obj1 - 125.0) + 12.0 * (t_c + 2 - sj.coins))
    cost = dp + dy * 0.1 + dfv * 10.0 + dlak * 0.1 + act_pen + c_pen
    return cost, dp, dy, dfv, dlak, sj.coins, got1, d_obj1

best_a = eval_a(pads_a)
print("Patch A2 init:", best_a)
t0 = time.time()
for step in [25, 12, 6, 3, 1]:
    for rnd in range(5):
        imp = False
        for idx in range(N_A):
            for ci in (1, 2):
                orig = pads_a[idx][ci]
                for delta in (step, -step):
                    nv = max(-128, min(127, orig + delta))
                    if nv == orig: continue
                    pads_a[idx][ci] = nv
                    res = eval_a(pads_a)
                    if res[0] < best_a[0] - 1e-7:
                        best_a = res; orig = nv; imp = True
                    else:
                        pads_a[idx][ci] = orig
        if not imp: break
    print(f"Patch A2 step={step:2d} ({time.time()-t0:.1f}s): dp={best_a[1]:.4f} dy={best_a[2]} dfv={best_a[3]:.4f} dlak={best_a[4]} c={best_a[5]} got1={best_a[6]} d1={best_a[7]:.1f}")

# Step to r=685!
jp_gen.copy_to(st383, g); sj.refresh_base()
for b, sx, sy in pads_a: g.step_game(GamePad(b, sx, sy))
for r in range(416, 685): g.step_game(pus[US_L22A1 + r])
st685 = jp_gen.copy(g)
print(f"After Patch A2 -> r=684: L{sj.level}A{sj.area} c={sj.coins} pos={tuple(round(v,2) for v in sj.pos)}")

# === STEP 2: Patch B (r=685..708) -> grab obj[37] (+1 STATIC!) AND lock US[708]! ===
t_pos, t_yaw, t_fv, t_act, t_lak, t_c = us_states[708]
N_B = 708 - 685 + 1
pads_b = [[pus[US_L22A1 + 685 + i].button, pus[US_L22A1 + 685 + i].stick_x, pus[US_L22A1 + 685 + i].stick_y] for i in range(N_B)]

def eval_b(pads):
    jp_gen.copy_to(st685, g); sj.refresh_base()
    d37 = 9999.0
    for k, (b, sx, sy) in enumerate(pads):
        r = 685 + k
        g.step_game(GamePad(b, sx, sy))
        if 692 <= r <= 696:
            d = math.hypot(sj.pos[0] + 2440.0, sj.pos[2] + 2286.0)
            if d < d37: d37 = d
    o37 = sj.base + jp_core.JP["gObjectPool"] + 37 * 0x260
    got37 = (ctypes.c_uint16.from_address(o37 + 0x74).value == 0)
    p = sj.pos
    dp = math.sqrt((p[0]-t_pos[0])**2 + (p[1]-t_pos[1])**2 + (p[2]-t_pos[2])**2)
    dy = abs(s16diff(sj.yaw, t_yaw))
    dfv = abs(sj.fvel - t_fv)
    lak = ctypes.c_int16.from_address(sj.base + jp_core.JP["gLakituState"] + 0x5c).value
    dlak = abs(s16diff(lak, t_lak))
    act_pen = 0.0 if (sj.action & 0xfff) == (t_act & 0xfff) else 5000.0
    c_pen = 0.0 if got37 else (1.5 * max(0.0, d37 - 125.0) + 15.0)
    cost = dp + dy * 0.1 + dfv * 10.0 + dlak * 0.1 + act_pen + c_pen
    return cost, dp, dy, dfv, dlak, sj.coins, got37, d37

best_b = eval_b(pads_b)
for step in [12, 5, 2, 1]:
    for rnd in range(5):
        imp = False
        for idx in range(N_B):
            for ci in (1, 2):
                orig = pads_b[idx][ci]
                for delta in (step, -step):
                    nv = max(-128, min(127, orig + delta))
                    if nv == orig: continue
                    pads_b[idx][ci] = nv
                    res = eval_b(pads_b)
                    if res[0] < best_b[0] - 1e-7:
                        best_b = res; orig = nv; imp = True
                    else:
                        pads_b[idx][ci] = orig
        if not imp: break
print(f"Patch B final: dp={best_b[1]:.5f} dy={best_b[2]} dfv={best_b[3]:.5f} c={best_b[5]} got37={best_b[6]}")

jp_gen.copy_to(st685, g); sj.refresh_base()
for b, sx, sy in pads_b: g.step_game(GamePad(b, sx, sy))
st709 = jp_gen.copy(g)

# === STEP 3: Scan r=709..782 for clean +0f L22A2 Volcano entry WITH Mr.I #2 DEAD (act==3 at r=978)! ===
hits = []
for rn in range(709, 783):
    o = pus[US_L22A1 + rn]
    for dsx, dsy in [(0,0),(1,0),(-1,0),(0,1),(0,-1),(2,0),(-2,0),(0,2),(0,-2)]:
        if dsx == 0 and dsy == 0 and rn > 709: continue
        nx = max(-128, min(127, o.stick_x + dsx)); ny = max(-128, min(127, o.stick_y + dsy))
        jp_gen.copy_to(st709, g); sj.refresh_base()
        mri2_978 = 0; bc1092 = None
        for r in range(709, 1360):
            p = GamePad(o.button, nx, ny) if r == rn else pus[US_L22A1 + r]
            g.step_game(p)
            if r == 785 and sj.level != 22: break
            if r == 978:
                o28 = sj.base + jp_core.JP["gObjectPool"] + 28 * 0x260
                mri2_978 = ctypes.c_int32.from_address(o28 + 0x14c).value
            if r == 1092 and mri2_978 == 3:
                pool = sj.base + jp_core.JP["gObjectPool"]
                for i in range(240):
                    bo = pool + i * 0x260
                    if not ctypes.c_uint16.from_address(bo + 0x74).value: continue
                    if not (ctypes.c_uint32.from_address(bo + 0x130).value & 0x10): continue
                    ox = ctypes.c_float.from_address(bo + 0xa0).value
                    oy = ctypes.c_float.from_address(bo + 0xa4).value
                    oz = ctypes.c_float.from_address(bo + 0xa8).value
                    if abs(ox - 6673) < 600 and abs(oz + 3060) < 600:
                        bc1092 = (round(ox,1), round(oy,1), round(oz,1))
        if sj.level == 22 and sj.area == 2:
            hits.append((sj.coins, mri2_978, rn, dsx, dsy, bc1092))
hits.sort(reverse=True, key=lambda x: (x[0], x[1]))
print(f"\nFound {len(hits)} clean +0f L22A2 entries! Top 12:")
for h in hits[:12]:
    print(" ", h)
json.dump({"pads_a": pads_a, "pads_b": pads_b, "top_hits": hits[:12]},
          open(f"{ROOT}/tools/old_star_opt/scout-4/v053_patch_a2b.json", "w"))
