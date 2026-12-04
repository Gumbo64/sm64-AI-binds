import os, sys, math, ctypes, json
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p53 = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-1/v053_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)
lk = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_lock_r382_mri1_red2.json"))
pab = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_patch_a2b.json"))
l2 = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_link2_e10_1185.json"))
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

# Get target JP[1220], JP[1315], and all 8 coin pickup positions in 1221..1315!
coin_pts = []
prev_c = 0
for i in range(JP_L22A1 + 1316):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
    r = i - JP_L22A1
    if r == 1220: t1220 = (sj.pos, sj.yaw, sj.fvel, sj.action, get_lak(sj), sj.coins)
    elif r == 1315: t1315 = (sj.pos, sj.yaw, sj.fvel, sj.action, get_lak(sj), sj.coins)
    if 1221 <= r <= 1315 and sj.coins > prev_c:
        coin_pts.append((r, sj.pos))
    prev_c = sj.coins
print("8 coin pickup frames/positions in 1221..1315:")
for r, p in coin_pts:
    print(f"  r={r}: ({p[0]:.1f}, {p[1]:.1f}, {p[2]:.1f})")

g2 = jp_gen.create_game(); sj2 = jp_core.FastState(g2, jp_core.JP)
for i in range(JP_L22A1): g2.step_game(p53[i])
ctypes.c_uint16.from_address(sj2.base + jp_core.JP["gRandomSeed16"]).value = 0xc35c
for r in range(1096):
    o = base_l22[r]
    if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
    g2.step_game(o)
st1096 = jp_gen.copy(g2)

# Step A: Reproduce JP[1220] dp=14.41u
pads_to_1220 = [list(x) for x in l2["pads"]] + [[base_l22[r].button, base_l22[r].stick_x, base_l22[r].stick_y] for r in range(1186, 1221)]
N1 = len(pads_to_1220)
jp_gen.copy_to(st1096, g2); sj2.refresh_base()
for b, sx, sy in pads_to_1220[:N1 - 45]: g2.step_game(GamePad(b, sx, sy))
st_sub1 = jp_gen.copy(g2)
tail1 = pads_to_1220[N1 - 45:]

def eval1220(t_ps):
    jp_gen.copy_to(st_sub1, g2); sj2.refresh_base()
    for b, sx, sy in t_ps: g2.step_game(GamePad(b, sx, sy))
    dp = math.dist(sj2.pos, t1220[0]); dy = abs(s16diff(sj2.yaw, t1220[1])); dfv = abs(sj2.fvel - t1220[2])
    pen = (5000.0 if sj2.action != t1220[3] else 0.0) + (2000.0 * max(0, 84 - sj2.coins))
    return pen + dp + 0.1 * dy + 30.0 * dfv, dp

b1 = eval1220(tail1)
for step in (64, 32, 16, 8, 4, 2, 1):
    for _ in range(2):
        imp = False
        for i in range(len(tail1)):
            for ch in (1, 2):
                orig = tail1[i][ch]
                for d in (step, -step):
                    nv = max(-128, min(127, orig + d))
                    if nv == orig: continue
                    tail1[i][ch] = nv
                    res = eval1220(tail1)
                    if res[0] < b1[0] - 1e-6: b1 = res; orig = nv; imp = True
                    else: tail1[i][ch] = orig
        if not imp: break
pads_1220 = pads_to_1220[:N1 - 45] + tail1

jp_gen.copy_to(st1096, g2); sj2.refresh_base()
for b, sx, sy in pads_1220: g2.step_game(GamePad(b, sx, sy))
st1220 = jp_gen.copy(g2)

# Step B: ex2=+12f (insert 2 extra flat ground frames at r=1275) WITH smooth min-distance hinge to all 8 coin_pts!
add_f = 2
tail2 = []
for r in range(1221, 1316):
    tail2.append([base_l22[r].button, base_l22[r].stick_x, base_l22[r].stick_y])
    if r == 1275:
        for _ in range(add_f):
            tail2.append([0, base_l22[r].stick_x, base_l22[r].stick_y])

def eval1315(t_ps):
    jp_gen.copy_to(st1220, g2); sj2.refresh_base()
    min_ds = [1e9] * len(coin_pts)
    for b, sx, sy in t_ps:
        g2.step_game(GamePad(b, sx, sy))
        mp = sj2.pos
        for ci, (_, cp) in enumerate(coin_pts):
            d = math.dist(mp, cp)
            if d < min_ds[ci]: min_ds[ci] = d
    dp = math.dist(sj2.pos, t1315[0]); dy = abs(s16diff(sj2.yaw, t1315[1])); dfv = abs(sj2.fvel - t1315[2])
    dlak = abs(s16diff(get_lak(sj2), t1315[4]))
    pen = (5000.0 if sj2.action != t1315[3] else 0.0)
    if sj2.coins < 92:
        pen += 2000.0 * (92 - sj2.coins) + sum(min_ds) * 4.0
    return pen + dp + 0.1 * dy + 30.0 * dfv + 0.05 * dlak, dp, dy, dfv, dlak, sj2.coins, sj2.action == t1315[3], min_ds

b2 = eval1315(tail2)
print(f"\nex2=+12f init: dp={b2[1]:.2f} dy={b2[2]} dfv={b2[3]:.3f} c={b2[5]} max_coin_d={max(b2[7]):.1f}")
for cycle in range(2):
    for step in (64, 32, 16, 8, 4, 2, 1):
        for _ in range(3):
            imp = False
            for i in range(len(tail2)):
                for ch in (1, 2):
                    orig = tail2[i][ch]
                    for d in (step, -step):
                        nv = max(-128, min(127, orig + d))
                        if nv == orig: continue
                        tail2[i][ch] = nv
                        res = eval1315(tail2)
                        if res[0] < b2[0] - 1e-6: b2 = res; orig = nv; imp = True
                        else: tail2[i][ch] = orig
            if not imp: break
        print(f"  c{cycle} step={step:2d}: dp={b2[1]:.5f} dy={b2[2]} dfv={b2[3]:.5f} dlak={b2[4]} c={b2[5]} act={b2[6]} max_cd={max(b2[7]):.1f}")
    if b2[5] >= 92 and b2[1] < 0.1 and b2[2] < 5: break

full_l2 = pads_1220 + tail2

# Verify rollout into L22A2 Volcano (step up to r=1362 so we see exact Volcano load frame!)
for label, rng_inj in [("base_l22 (91c)", None), ("off=-10 (92c!!)", 0xc35c), ("off=-6 (92c!!)", 0x16ab), ("off=+3 (92c!!)", 0x1a77)]:
    g3 = jp_gen.create_game(); sj3 = jp_core.FastState(g3, jp_core.JP)
    for i in range(JP_L22A1): g3.step_game(p53[i])
    if rng_inj is not None:
        ctypes.c_uint16.from_address(sj3.base + jp_core.JP["gRandomSeed16"]).value = rng_inj
    for r in range(1096):
        o = base_l22[r]
        if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
        g3.step_game(o)
    for b, sx, sy in full_l2: g3.step_game(GamePad(b, sx, sy))
    volc_r = None
    for r in range(1316, 1365):
        g3.step_game(base_l22[min(1359, r)])
        if sj3.level == 22 and sj3.area == 2 and volc_r is None:
            volc_r = r
            print(f"  ROLLOUT {label}: *** ENTERED L22A2 AT r_us={r} (ex2_eff=+{12 + r - 1359}f) coins={sj3.coins} pos=({sj3.pos[0]:.1f},{sj3.pos[1]:.1f},{sj3.pos[2]:.1f}) ***")
            break
    if volc_r is None:
        print(f"  ROLLOUT {label}: L{sj3.level}A{sj3.area} coins={sj3.coins} pos=({sj3.pos[0]:.1f},{sj3.pos[1]:.1f},{sj3.pos[2]:.1f})")

if volc_r is not None and sj3.coins >= 92:
    out_path = f"{ROOT}/tools/old_star_opt/scout-4/v053_link2_e12_92c_VOLCANO.json"
    json.dump({"ex2": 12, "volc_r_us": volc_r, "r_start": 1096, "r_end_us": 1315, "pads": full_l2, "dp1315": b2[1], "dy1315": b2[2], "dfv1315": b2[3], "c_volcano": sj3.coins}, open(out_path, "w"))
    print(f"\n*** LINK 2 100% BANKED -> 92 COINS IN L22A2 VOLCANO!! SAVED {out_path}!! ***")
