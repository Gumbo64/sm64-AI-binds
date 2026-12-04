import os, sys, math, ctypes, json, random
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
V053_BASE = f"{ROOT}/runs/old_star_opt/scout-1/v053_opt.m64"
_, p53 = jp_core.load_m64(V053_BASE)
_, pus = jp_core.load_m64(jp_core.US_M64)

JP_L22A1 = 94659; US_L22A1 = 66235

us_gen = SM64GameGenerator.from_file(jp_core.US_ROM)
gu = us_gen.create_game(); su = jp_core.FastState(gu, jp_core.US)
for i in range(US_L22A1): gu.step_game(pus[i])
us_tr = {}
for rel in range(375):
    gu.step_game(pus[US_L22A1 + rel])
    if 270 <= rel <= 372:
        us_tr[rel] = (su.pos, su.fvel, su.yaw, su.action, su.coins, su.lakitu_yaw)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_L22A1): g.step_game(p53[i])
for rel in range(270): g.step_game(pus[US_L22A1 + rel])
st270 = jp_gen.copy(g)

TGT_REL = 370
tp, tfv, tyaw, tact, tc, tlak = us_tr[TGT_REL]

def make_seed(jrel=278):
    seq = []
    for i in range(TGT_REL - 270 + 1):
        r = 270 + i
        orig = pus[US_L22A1 + r]
        btn = orig.button
        if 275 <= r <= 284:
            btn = (btn & ~0x8000) | (0x8000 if jrel <= r < jrel + 5 else 0)
        seq.append([btn, orig.stick_x, orig.stick_y])
    return seq

def eval_seq(seq, use_wp=True):
    jp_gen.copy_to(st270, g); sj.refresh_base()
    wp_err = 0.0
    for idx, (b, sx, sy) in enumerate(seq):
        g.step_game(GamePad(b, sx, sy))
        r = 270 + idx
        if use_wp and r in (295, 310, 325, 336):
            up = us_tr[r][0]
            wp_err += math.hypot(sj.pos[0]-up[0], sj.pos[2]-up[2]) * 0.015
    p = sj.pos
    dp = math.hypot(p[0]-tp[0], p[2]-tp[2])
    dy_h = abs(p[1] - tp[1])
    dyaw = abs(((sj.yaw - tyaw + 32768) % 65536) - 32768)
    dlak = abs(((sj.lakitu_yaw - tlak + 32768) % 65536) - 32768)
    dfv = abs(sj.fvel - tfv)
    coin_pen = 500.0 if sj.coins < tc else 0.0
    act_pen = 500.0 if sj.action != tact else 0.0
    loss = dp + 5.0 * dy_h + 0.06 * dyaw + 0.04 * dlak + 25.0 * dfv + coin_pen + act_pen + wp_err
    return loss, dp, dyaw, dlak, dfv, sj.coins, sj.action, p

rng = random.Random(101)
best_seq = make_seed(278)
best_res = eval_seq(best_seq, True)
N = len(best_seq)
print(f"Init (N={N}f, +0f): loss={best_res[0]:.2f} dp={best_res[1]:.1f} c={best_res[5]}")

# Phase 1 (gens 0..99): coarse with waypoint guidance so Mario circles Mr. I cleanly
# Phase 2 (gens 100..499): ZERO wp_err, surgical precision to dp < 0.05u, dyaw == 0, dlak < 20, dfv < 0.01!
for gen in range(500):
    use_wp = (gen < 90)
    if gen == 90:
        best_res = eval_seq(best_seq, False)
        print(f"--- Phase 2 (no wp_err): loss={best_res[0]:.2f} dp={best_res[1]:.2f} dyaw={best_res[2]} dlak={best_res[3]} dfv={best_res[4]:.3f} ---")
    sigma = 40.0 if gen < 60 else (20.0 if gen < 140 else (8.0 if gen < 260 else (3.0 if gen < 380 else 1.2)))
    cand_best = None
    for _ in range(16):
        c = [list(x) for x in best_seq]
        k_mut = rng.choice([1, 2, 3, 5]) if gen < 250 else rng.choice([1, 2])
        for _m in range(k_mut):
            i0 = rng.randint(5, N - 1)
            w = rng.randint(1, 5) if gen < 250 else rng.randint(1, 2)
            dx = int(round(rng.gauss(0, sigma)))
            dy = int(round(rng.gauss(0, sigma)))
            for j in range(i0, min(N, i0 + w)):
                c[j][1] = max(-128, min(127, c[j][1] + dx))
                c[j][2] = max(-128, min(127, c[j][2] + dy))
        if gen < 150 and rng.random() < 0.12:
            j0 = rng.randint(64, 71)
            for j in range(63, 76): c[j][0] &= ~0x8000
            for j in range(j0, min(N, j0 + 5)): c[j][0] |= 0x8000
        res = eval_seq(c, use_wp)
        if cand_best is None or res[0] < cand_best[0][0]:
            cand_best = (res, c)
    if cand_best[0][0] < best_res[0]:
        best_res, best_seq = cand_best
        if gen % 25 == 0 or (not use_wp and best_res[1] < 1.0):
            print(f"  gen={gen:3d} loss={best_res[0]:7.3f} dp={best_res[1]:6.3f} dyaw={best_res[2]:4d} dlak={best_res[3]:4d} dfv={best_res[4]:.3f} c={best_res[5]}")
        if not use_wp and best_res[1] < 0.08 and best_res[2] <= 2 and best_res[3] <= 10 and best_res[4] < 0.02 and best_res[5] >= tc:
            print("  *** SURGICAL SUB-0.08u +0f LOCK ACHIEVED!! ***")
            break

# Test FULL verbatim US replay from rel=371..1359!!
jp_gen.copy_to(st270, g); sj.refresh_base()
for (b, sx, sy) in best_seq: g.step_game(GamePad(b, sx, sy))
print(f"\nAt rel=370: JP pos={tuple(round(v,3) for v in sj.pos)} fv={sj.fvel:.3f} y={sj.yaw} lak={sj.lakitu_yaw} c={sj.coins}")
print(f"   US ref : US pos={tuple(round(v,3) for v in tp)} fv={tfv:.3f} y={tyaw} lak={tlak} c={tc}")

us_gen.copy_to(us_gen.create_game(), gu) # recreate clean US at rel=370 for diff trace
gu = us_gen.create_game(); su = jp_core.FastState(gu, jp_core.US)
for i in range(US_L22A1 + TGT_REL + 1): gu.step_game(pus[i])

entered_volc = None
first_drift = None
for r2 in range(TGT_REL + 1, 1365):
    pad = pus[US_L22A1 + r2]
    g.step_game(pad); gu.step_game(pad)
    d = math.sqrt(sum((a-b)**2 for a,b in zip(sj.pos, su.pos)))
    if d > 5.0 and first_drift is None:
        first_drift = (r2, d, sj.pos, su.pos, sj.coins, su.coins)
    if sj.level == 22 and sj.area == 2:
        entered_volc = (r2, sj.coins, tuple(round(v,1) for v in sj.pos), hex(sj.rng))
        break
print(f"First drift >5u: {first_drift}")
print(f"Verbatim tail rel=371..1359: entered_volc={entered_volc} (end L{sj.level}A{sj.area} c={sj.coins} pos={tuple(round(v,1) for v in sj.pos)})")
if entered_volc or best_res[1] < 2.0:
    with open(f"{ROOT}/tools/old_star_opt/scout-4/v053_rel370_exact.json", "w") as fp:
        json.dump({"extra": 0, "dp": best_res[1], "dyaw": best_res[2], "dlak": best_res[3], "entered_volc": entered_volc, "pads_270_370": best_seq}, fp)
