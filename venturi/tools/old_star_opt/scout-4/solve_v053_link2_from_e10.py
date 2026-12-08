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

def get_lak(s): return ctypes.c_int16.from_address(s.base + jp_core.JP["gLakituState"] + 0x5c).value

# Get target JP[1160] and JP[1185]
for i in range(JP_L22A1 + 1186):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
    r = i - JP_L22A1
    if r == 1160: t1160 = (sj.pos, sj.yaw, sj.fvel, sj.action, get_lak(sj), sj.coins)
    elif r == 1185: t1185 = (sj.pos, sj.yaw, sj.fvel, sj.action, get_lak(sj), sj.coins)
print(f"JP[1160]: c={t1160[5]} pos={tuple(round(v,1) for v in t1160[0])} fv={t1160[2]:.2f}")
print(f"JP[1185]: c={t1185[5]} pos={tuple(round(v,1) for v in t1185[0])} fv={t1185[2]:.2f}")

# Build st1096 on base_l22 (known_adrop r=1058,1064,1065 -> c=75!)
g2 = jp_gen.create_game(); sj2 = jp_core.FastState(g2, jp_core.JP)
for i in range(JP_L22A1 + 1096):
    if i < JP_L22A1: g2.step_game(p53[i])
    else:
        r = i - JP_L22A1; o = base_l22[r]
        if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
        g2.step_game(o)
st1096 = jp_gen.copy(g2)
print(f"base st1096: c={sj2.coins} pos={tuple(round(v,1) for v in sj2.pos)}")

# Step 1: Reproduce ex2=+10f lock to JP[1160] (exactly like solve_v053_p2_from_e8.py!)
TGT_2 = 1160
def eval1160(pads):
    jp_gen.copy_to(st1096, g2); sj2.refresh_base()
    for b, sx, sy in pads: g2.step_game(GamePad(b, sx, sy))
    p = sj2.pos
    dp = math.dist(p, t1160[0]); dy = abs(s16diff(sj2.yaw, t1160[1])); dfv = abs(sj2.fvel - t1160[2])
    dlak = abs(s16diff(get_lak(sj2), t1160[4]))
    act_pen = 0.0 if (sj2.action & 0xfff) == (t1160[3] & 0xfff) else 5000.0
    y_pen = 2000.0 if abs(p[1] - 307.0) > 5.0 else 0.0
    return dp + dy * 0.05 + dfv * 10.0 + dlak * 0.1 + act_pen + y_pen, dp, dy, dfv, sj2.coins

ex2 = 8
N8 = (TGT_2 + ex2) - 1096 + 1
pads8 = []
for i in range(N8):
    r = 1096 + i; u_idx = max(1096, min(TGT_2, r - ex2)); o = base_l22[u_idx]
    b = o.button & ~0x8000
    if 1119 <= r <= 1125 or 1145 <= r <= 1152: b |= 0x8000
    pads8.append([b, o.stick_x, o.stick_y])
best8 = eval1160(pads8)
for step in [25, 12, 6, 3, 1]:
    for _ in range(4):
        imp = False
        for idx in range(N8):
            for ci in (1, 2):
                orig = pads8[idx][ci]
                for delta in (step, -step):
                    nv = max(-128, min(127, orig + delta))
                    if nv == orig: continue
                    pads8[idx][ci] = nv
                    res = eval1160(pads8)
                    if res[0] < best8[0] - 1e-6: best8 = res; orig = nv; imp = True
                    else: pads8[idx][ci] = orig
        if not imp: break

pads10 = [list(x) for x in pads8] + [[0, pads8[-1][1], pads8[-1][2]] for _ in range(2)]
best10 = eval1160(pads10)
for step in [20, 10, 5, 2, 1]:
    for _ in range(5):
        imp = False
        for idx in range(max(0, len(pads10) - 35), len(pads10)):
            for ci in (1, 2):
                orig = pads10[idx][ci]
                for delta in (step, -step):
                    nv = max(-128, min(127, orig + delta))
                    if nv == orig: continue
                    pads10[idx][ci] = nv
                    res = eval1160(pads10)
                    if res[0] < best10[0] - 1e-6: best10 = res; orig = nv; imp = True
                    else: pads10[idx][ci] = orig
        if not imp: break
print(f"Step 1 JP[1160] ex2=+10f: dp={best10[1]:.5f} dy={best10[2]} dfv={best10[3]:.5f} c1160={best10[4]}")

# Step 2: Inspect what happens on r_us=1161..1185 after pads10!
jp_gen.copy_to(st1096, g2); sj2.refresh_base()
for b, sx, sy in pads10: g2.step_game(GamePad(b, sx, sy))
st1160 = jp_gen.copy(g2)
for r in range(1161, 1186):
    g2.step_game(base_l22[r])
    if r in (1165, 1170, 1175, 1178, 1182, 1185):
        print(f"  raw 1161..1185 r_us={r}: c={sj2.coins} act=0x{sj2.action:x} pos=({sj2.pos[0]:.1f},{sj2.pos[1]:.1f},{sj2.pos[2]:.1f}) fv={sj2.fvel:.2f}")

# Step 3: Polish pads10[-15:] + base_l22[1161..1185] (40 frames total!) to steer around obj[64] Small Bully, grab all coins (c1185 == 83!), and lock JP[1185]!
pads_full = [list(x) for x in pads10] + [[base_l22[r].button, base_l22[r].stick_x, base_l22[r].stick_y] for r in range(1161, 1186)]
N_full = len(pads_full)

def eval1185(ps):
    jp_gen.copy_to(st1096, g2); sj2.refresh_base()
    for b, sx, sy in ps: g2.step_game(GamePad(b, sx, sy))
    dp = math.dist(sj2.pos, t1185[0]); dy = abs(s16diff(sj2.yaw, t1185[1])); dfv = abs(sj2.fvel - t1185[2])
    dlak = abs(s16diff(get_lak(sj2), t1185[4]))
    pen = (5000.0 if sj2.action != t1185[3] else 0.0) + (1500.0 * max(0, 83 - sj2.coins))
    return pen + dp + 0.1 * dy + 30.0 * dfv + 0.05 * dlak, dp, dy, dfv, dlak, sj2.coins, sj2.action == t1185[3]

b_full = eval1185(pads_full)
print(f"Step 3 init JP[1185]: dp={b_full[1]:.2f} dy={b_full[2]} dfv={b_full[3]:.3f} c1185={b_full[5]} act={b_full[6]}")
for step in (64, 32, 16, 8, 4, 2, 1):
    for _ in range(4):
        imp = False
        for idx in range(N_full - 45, N_full):
            for ci in (1, 2):
                orig = pads_full[idx][ci]
                for delta in (step, -step):
                    nv = max(-128, min(127, orig + delta))
                    if nv == orig: continue
                    pads_full[idx][ci] = nv
                    res = eval1185(pads_full)
                    if res[0] < b_full[0] - 1e-6: b_full = res; orig = nv; imp = True
                    else: pads_full[idx][ci] = orig
        if not imp: break
    print(f"  step={step:2d}: dp={b_full[1]:.5f} dy={b_full[2]} dfv={b_full[3]:.5f} dlak={b_full[4]} c1185={b_full[5]} act={b_full[6]}")

# Roll out to Volcano on base_l22 (expect 91c) AND on off=-10 (expect 92c!!)!
for label, rng_inj in [("base_l22 (expect 91c)", None), ("off=-10 (expect 92c!)", 0xc35c)]:
    g3 = jp_gen.create_game(); sj3 = jp_core.FastState(g3, jp_core.JP)
    for i in range(JP_L22A1): g3.step_game(p53[i])
    if rng_inj is not None:
        ctypes.c_uint16.from_address(sj3.base + jp_core.JP["gRandomSeed16"]).value = rng_inj
    for r in range(1096):
        o = base_l22[r]
        if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
        g3.step_game(o)
    for b, sx, sy in pads_full: g3.step_game(GamePad(b, sx, sy))
    for r in range(1186, 1360): g3.step_game(base_l22[r])
    print(f"  ROLLOUT {label}: L{sj3.level}A{sj3.area} coins={sj3.coins} pos=({sj3.pos[0]:.1f},{sj3.pos[1]:.1f},{sj3.pos[2]:.1f})")

if b_full[1] < 1.0 and b_full[5] >= 83:
    out_path = f"{ROOT}/tools/old_star_opt/scout-4/v053_link2_e10_1185.json"
    json.dump({"ex2": 10, "r_start": 1096, "r_end_us": 1185, "pads": pads_full, "dp": b_full[1], "dy": b_full[2], "dfv": b_full[3], "c1185_base": b_full[5]}, open(out_path, "w"))
    print(f"*** BANKED LINK 2 (ex2=+10f -> JP[1185] -> 91c base / 92c off=-10!): {out_path}!! ***")
