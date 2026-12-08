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

us_gen = SM64GameGenerator.from_file(jp_core.US_ROM)
gu = us_gen.create_game(); su = jp_core.FastState(gu, jp_core.US)
us_states = {}
for i in range(US_L22A1 + 1145):
    gu.step_game(pus[i])
    r = i - US_L22A1
    if r in (418, 565, 1135):
        us_states[r] = (su.pos, su.yaw, su.fvel, su.action,
                        ctypes.c_int16.from_address(su.base + jp_core.US["gLakituState"] + 0x5c).value, su.coins)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)

# === FIRST: Test Patch C (r=1065..1135) on our current 86-coin +0f trajectory to verify grabbing Mr.I #2 (+5 -> 91 coins!) ===
for i in range(JP_L22A1 + 1065):
    if i < JP_L22A1: g.step_game(p53[i])
    else:
        r = i - JP_L22A1
        if 264 <= r <= 382: p = GamePad(*lk["pads"][r - 264])
        elif 685 <= r <= 708: p = GamePad(*pab["pads_b"][r - 685])
        else: p = pus[US_L22A1 + r]
        g.step_game(p)
st1065 = jp_gen.copy(g)
c1064 = sj.coins
print(f"At r=1064: c={c1064} pos={tuple(round(v,2) for v in sj.pos)} act={sj.action:#x}")

# Print trajectory r=1075..1110 to see exact jump timing & Mario pos vs Blue Coin (6672, 535, -3067)!
for r in range(1065, 1110):
    g.step_game(pus[US_L22A1 + r])
    if 1075 <= r <= 1102 and (r % 2 == 0 or r in (1085, 1087, 1091, 1093)):
        print(f"  r={r}: pos=({sj.pos[0]:6.1f},{sj.pos[1]:5.1f},{sj.pos[2]:7.1f}) act={sj.action:#x} btn={pus[US_L22A1+r].button:#x} st=({pus[US_L22A1+r].stick_x},{pus[US_L22A1+r].stick_y})")

# Optimize Patch C: r=1065..1135 -> grab +5 Blue Coin (c1135 >= c1064 + 5!) AND lock US[1135]!
t_pos, t_yaw, t_fv, t_act, t_lak, _ = us_states[1135]
N_C = 1135 - 1065 + 1
pads_c = [[pus[US_L22A1 + 1065 + i].button, pus[US_L22A1 + 1065 + i].stick_x, pus[US_L22A1 + 1065 + i].stick_y] for i in range(N_C)]

def eval_c(pads, stage=1):
    jp_gen.copy_to(st1065, g); sj.refresh_base()
    min_d_bc = 9999.0
    for k, (b, sx, sy) in enumerate(pads):
        r = 1065 + k
        g.step_game(GamePad(b, sx, sy))
        if 1084 <= r <= 1098:
            d = math.sqrt((sj.pos[0]-6672.2)**2 + (sj.pos[1]+80.0-530.0)**2 + (sj.pos[2]+3067.5)**2)
            if d < min_d_bc: min_d_bc = d
    got_bc = (sj.coins >= c1064 + 5)
    p = sj.pos
    dp = math.sqrt((p[0]-t_pos[0])**2 + (p[1]-t_pos[1])**2 + (p[2]-t_pos[2])**2)
    dy = abs(s16diff(sj.yaw, t_yaw))
    dfv = abs(sj.fvel - t_fv)
    lak = ctypes.c_int16.from_address(sj.base + jp_core.JP["gLakituState"] + 0x5c).value
    dlak = abs(s16diff(lak, t_lak))
    act_pen = 0.0 if (sj.action & 0xfff) == (t_act & 0xfff) else 5000.0
    if stage == 1:
        bc_pen = 0.0 if got_bc else (20.0 * min_d_bc + 1000.0)
    else:
        bc_pen = 0.0 if got_bc else 5000.0
    cost = dp + dy * 0.05 + dfv * 10.0 + dlak * 0.1 + act_pen + bc_pen
    return cost, dp, dy, dfv, dlak, sj.coins, got_bc, min_d_bc

best_c = eval_c(pads_c, 1)
print("\nPatch C init:", best_c)
t0 = time.time()
for step in [30, 15, 7, 3, 1]:
    for rnd in range(5):
        imp = False
        for idx in range(N_C):
            for ci in (1, 2):
                orig = pads_c[idx][ci]
                for delta in (step, -step):
                    nv = max(-128, min(127, orig + delta))
                    if nv == orig: continue
                    pads_c[idx][ci] = nv
                    res = eval_c(pads_c, 1)
                    if res[0] < best_c[0] - 1e-6:
                        best_c = res; orig = nv; imp = True
                    else:
                        pads_c[idx][ci] = orig
        if not imp: break
    print(f"Patch C step={step:2d} ({time.time()-t0:.1f}s): dp={best_c[1]:.4f} dy={best_c[2]} dfv={best_c[3]:.4f} dlak={best_c[4]} c={best_c[5]} got_bc={best_c[6]} d_bc={best_c[7]:.1f}")

# Test full replay to r=1359!
jp_gen.copy_to(st1065, g); sj.refresh_base()
for b, sx, sy in pads_c: g.step_game(GamePad(b, sx, sy))
for r in range(1136, 1360): g.step_game(pus[US_L22A1 + r])
print(f"After Patch C -> r=1359: L{sj.level}A{sj.area} coins={sj.coins} pos={tuple(round(v,1) for v in sj.pos)}")
json.dump({"start_rel": 1065, "tgt": 1135, "pads": pads_c, "coins_end": sj.coins},
          open(f"{ROOT}/tools/old_star_opt/scout-4/v053_patch_c.json", "w"))
