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

coin_pts = []; prev_c = 0
for i in range(JP_L22A1 + 1316):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
    r = i - JP_L22A1
    if r == 1220: t1220 = (sj.pos, sj.yaw, sj.fvel, sj.action)
    elif r == 1315: t1315 = (sj.pos, sj.yaw, sj.fvel, sj.action, get_lak(sj))
    if 1221 <= r <= 1315 and sj.coins > prev_c: coin_pts.append((r, sj.pos))
    prev_c = sj.coins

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

# Phase 1: Exact task-2677 -> get c==92 at r_us=1315 (add_f=2 -> len 97)!
tail2 = []
for r in range(1221, 1316):
    tail2.append([base_l22[r].button, base_l22[r].stick_x, base_l22[r].stick_y])
    if r == 1275:
        for _ in range(2): tail2.append([0, base_l22[r].stick_x, base_l22[r].stick_y])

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
    return pen + dp + 0.1 * dy + 30.0 * dfv + 0.05 * dlak, dp, dy, dfv, sj2.coins

b2 = eval1315(tail2)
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
print(f"Phase 1 DONE: dp1315={b2[1]:.3f} dy={b2[2]} dfv={b2[3]:.4f} c={b2[4]}")

# Phase 2: Starting 20 frames BEFORE end of tail2 (right after the last coin at r=1313 -> let's checkpoint 15 frames before end of tail2 OR right at end of tail2?
# Wait: check at which index of tail2 c reaches 92!)
jp_gen.copy_to(st1220, g2); sj2.refresh_base()
c92_idx = None
for idx, (b, sx, sy) in enumerate(tail2):
    g2.step_game(GamePad(b, sx, sy))
    if sj2.coins >= 92 and c92_idx is None:
        c92_idx = idx
        print(f"  Reached c=92 at tail2 idx={idx}/{len(tail2)} pos=({sj2.pos[0]:.1f},{sj2.pos[1]:.1f},{sj2.pos[2]:.1f}) act=0x{sj2.action:x} fv={sj2.fvel:.1f}")

# Checkpoint right AFTER c=92 is collected (idx = c92_idx + 1, or max(0, c92_idx - 2))!
cut = c92_idx + 1 if c92_idx is not None else len(tail2)
jp_gen.copy_to(st1220, g2); sj2.refresh_base()
for b, sx, sy in tail2[:cut]: g2.step_game(GamePad(b, sx, sy))
st_c92 = jp_gen.copy(g2)
print(f"Checkpoint st_c92 (cut={cut}): c={sj2.coins} pos=({sj2.pos[0]:.1f},{sj2.pos[1]:.1f},{sj2.pos[2]:.1f}) yaw={sj2.yaw} act=0x{sj2.action:x} fv={sj2.fvel:.1f}")

# Build final hop sequence from cut to Volcano hole (134.9, 102.0, -77.5) + 30 fade frames!
VOLC = (134.9, 102.0, -77.5)
rem_tail2 = tail2[cut:]
fin = [list(x) for x in rem_tail2] + [[base_l22[r].button, base_l22[r].stick_x, base_l22[r].stick_y] for r in range(1316, 1360)] + [[0, 0, 0] for _ in range(25)]

# Also try toggling A on frames 0..10 of fin so Mario jumps cleanly from the flat y=154 ground into the Volcano hole!
def eval_fin(ps):
    jp_gen.copy_to(st_c92, g2); sj2.refresh_base()
    min_v = 1e9
    for k, (b, sx, sy) in enumerate(ps):
        g2.step_game(GamePad(b, sx, sy))
        if sj2.level == 22 and sj2.area == 2:
            return float(k) - 10000.0, k, 0.0, sj2.coins
        dv = math.dist(sj2.pos, VOLC)
        if dv < min_v: min_v = dv
    return min_v, None, min_v, sj2.coins

bf = eval_fin(fin)
print(f"Phase 2 init: score={bf[0]:.1f} enter_k={bf[1]} min_v={bf[2]:.1f}")

# First scan jump-start frame (j_s in 0..8, j_len in 1..15) + uniform stick (sx, sy) to quickly land in Volcano hole!
if bf[1] is None:
    best_grid = bf
    best_fin = [list(x) for x in fin]
    for j_s in range(0, 7):
        for j_l in (1, 5, 10, 15):
            for sx in (-127, -64, 0, 64, 127):
                for sy in (-127, -64, 0, 64, 127):
                    cand = [list(x) for x in fin]
                    for k in range(30):
                        b = 0x8000 if (j_s <= k < j_s + j_l) else 0
                        cand[k] = [b, sx, sy]
                    res = eval_fin(cand)
                    if res[0] < best_grid[0]:
                        best_grid = res; best_fin = cand
    fin = best_fin; bf = best_grid
    print(f"Phase 2 grid: score={bf[0]:.1f} enter_k={bf[1]} min_v={bf[2]:.1f}")

# Polish fin[0..35] with coordinate descent to enter L22A2 as early as possible!
for step in (64, 32, 16, 8, 4, 2, 1):
    for _ in range(3):
        imp = False
        hi = min(35, (bf[1] - 20) if bf[1] is not None else 35)
        for i in range(max(1, hi)):
            for ch in (1, 2):
                orig = fin[i][ch]
                for d in (step, -step):
                    nv = max(-128, min(127, orig + d))
                    if nv == orig: continue
                    fin[i][ch] = nv
                    res = eval_fin(fin)
                    if res[0] < bf[0] - 1e-6: bf = res; orig = nv; imp = True
                    else: fin[i][ch] = orig
        if not imp: break
    print(f"  Phase2 step={step:2d}: enter_k={bf[1]} min_v={bf[2]:.2f} c={bf[3]}")

if bf[1] is not None:
    full_l2 = pads_1220 + tail2[:cut] + fin[:bf[1] + 1]
    l22a1_len = 1096 + len(full_l2)
    ex2_eff = l22a1_len - 1360
    print(f"\n*** ENTERED L22A2 VOLCANO!! L22A1_len={l22a1_len}f (ex2_eff={ex2_eff:+d}f!!) ***")
    ok_all = True
    for label, rng_inj in [("base_l22 (91c)", None), ("off=-10 (92c)", 0xc35c), ("off=-6 (92c)", 0x16ab), ("off=+3 (92c)", 0x1a77)]:
        g3 = jp_gen.create_game(); sj3 = jp_core.FastState(g3, jp_core.JP)
        for i in range(JP_L22A1): g3.step_game(p53[i])
        if rng_inj is not None:
            ctypes.c_uint16.from_address(sj3.base + jp_core.JP["gRandomSeed16"]).value = rng_inj
        for r in range(1096):
            o = base_l22[r]
            if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
            g3.step_game(o)
        for b, sx, sy in full_l2: g3.step_game(GamePad(b, sx, sy))
        print(f"  {label:16s}: L{sj3.level}A{sj3.area} coins={sj3.coins} pos=({sj3.pos[0]:.1f},{sj3.pos[1]:.1f},{sj3.pos[2]:.1f})")
        if rng_inj is not None and not (sj3.level == 22 and sj3.area == 2 and sj3.coins >= 92):
            ok_all = False
    if ok_all:
        out_path = f"{ROOT}/tools/old_star_opt/scout-4/v053_link2_92c_VOLCANO.json"
        json.dump({"ex2_eff": ex2_eff, "r_start": 1096, "l22a1_len": l22a1_len, "pads": full_l2}, open(out_path, "w"))
        print(f"\n*** BOOM!! LINK 2 100% BANKED AT ex2_eff={ex2_eff:+d}f -> 92 COINS IN L22A2 VOLCANO ON ALL 3 SEEDS!! SAVED {out_path}!! ***")
