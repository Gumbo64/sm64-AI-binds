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
        us_tr[rel] = (su.pos, su.fvel, su.yaw, su.action, su.coins)

# Check exact US jump at rel=336..340 and landing at rel=365..370
for r in (334, 335, 336, 337, 338, 365, 366, 367, 368, 369, 370):
    p, fv, y, a, c = us_tr[r]
    pad = pus[US_L22A1 + r]
    print(f"US rel={r}: pos=({p[0]:7.1f},{p[1]:5.1f},{p[2]:7.1f}) fv={fv:5.2f} y={y:6d} a={a&0xfff:03x} c={c} pad=({pad.button:#06x},{pad.stick_x:4d},{pad.stick_y:4d})")

# Target: US[370] (AFTER fv clamps to 64.000 AND after grabbing Red Coin #1 at rel=368!!)
# Even better: target US[336] FIRST (just 66 frames from rel=270!), wait: at rel=370 fv is AUTOMATICALLY 64.000!
# Let's optimize rel=270..370 (+0f exact!! 101 frames!) directly against US[370] (pos, yaw, fv=64.0, c=7) + Mr. I spin progress!
# Wait: to preserve Mr. I spin progress (so Mr. I dies at rel=488..494!), keep Mario circling Mr. I at (-3135, 307, 3470) on rel=286..336!
jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_L22A1): g.step_game(p53[i])
for rel in range(270): g.step_game(pus[US_L22A1 + rel])
st270 = jp_gen.copy(g)

# Build initial seed: US pads for rel=270..370 EXCEPT jrel=278 (hold 5f) instead of 279!
TGT_REL = 370
tp, tfv, tyaw, tact, tc = us_tr[TGT_REL]

def make_seed(jrel=278, extra=0):
    seq = []
    for i in range(TGT_REL - 270 + extra):
        r = min(TGT_REL, 270 + i)
        orig = pus[US_L22A1 + r]
        btn = orig.button
        if 275 <= r <= 284:
            btn = (btn & ~0x8000) | (0x8000 if jrel <= r < jrel + 5 else 0)
        seq.append([btn, orig.stick_x, orig.stick_y])
    return seq

def eval_seq(seq, extra=0):
    jp_gen.copy_to(st270, g); sj.refresh_base()
    # Check waypoints along US[290..365] so Mario still circles Mr. I and jumps cleanly at rel=337!
    wp_err = 0.0
    for idx, (b, sx, sy) in enumerate(seq):
        g.step_game(GamePad(b, sx, sy))
        r = 270 + idx
        if r in (295, 305, 315, 325, 335, 355):
            up = us_tr[min(TGT_REL, r)][0]
            wp_err += math.hypot(sj.pos[0]-up[0], sj.pos[2]-up[2]) * 0.01
    p = sj.pos
    dp = math.hypot(p[0]-tp[0], p[2]-tp[2])
    dy_h = abs(p[1] - tp[1])
    dyaw = abs(((sj.yaw - tyaw + 32768) % 65536) - 32768)
    dfv = abs(sj.fvel - tfv)
    coin_pen = 500.0 if sj.coins < tc else 0.0
    act_pen = 500.0 if sj.action != tact else 0.0
    loss = dp + 5.0 * dy_h + 0.05 * dyaw + 15.0 * dfv + coin_pen + act_pen + wp_err
    return loss, dp, dyaw, dfv, sj.coins, sj.action, p

rng = random.Random(42)
best_seq = make_seed(278, 0)
best_res = eval_seq(best_seq, 0)
print(f"\nInit seed (extra=0f): loss={best_res[0]:.2f} dp={best_res[1]:.1f} dyaw={best_res[2]} dfv={best_res[3]:.2f} c={best_res[4]} act={best_res[5]:#x}")

# Run fast (1+16) ES for 250 gens (~4 seconds!) on stick_x, stick_y (and jump timing around 336..339)!
# Freeze rel=270..277 except 273..278, allow steering on rel=275..370 (indices 5..100)!
N = len(best_seq)
for gen in range(300):
    sigma = 40.0 if gen < 80 else (18.0 if gen < 180 else (6.0 if gen < 240 else 2.0))
    cand_best = None
    for _ in range(16):
        c = [list(x) for x in best_seq]
        # Mutate a small window of 3..15 frames (correlated smooth perturbation works wonders for shell steering!)
        k_mut = rng.choice([1, 2, 4, 8])
        for _m in range(k_mut):
            i0 = rng.randint(5, N - 1)
            w = rng.randint(1, 6)
            dx = int(round(rng.gauss(0, sigma)))
            dy = int(round(rng.gauss(0, sigma)))
            for j in range(i0, min(N, i0 + w)):
                c[j][1] = max(-128, min(127, c[j][1] + dx))
                c[j][2] = max(-128, min(127, c[j][2] + dy))
        # Occasionally shift jump at rel=336..340 (idx=66..70) by +-1 frame
        if gen < 120 and rng.random() < 0.15:
            j0 = rng.randint(64, 70)
            for j in range(63, 76): c[j][0] &= ~0x8000
            for j in range(j0, min(N, j0 + 5)): c[j][0] |= 0x8000
        res = eval_seq(c, 0)
        if cand_best is None or res[0] < cand_best[0][0]:
            cand_best = (res, c)
    if cand_best[0][0] < best_res[0]:
        best_res, best_seq = cand_best
        if gen % 20 == 0 or best_res[1] < 2.0:
            print(f"  gen={gen:3d} loss={best_res[0]:7.2f} dp={best_res[1]:6.2f} dyaw={best_res[2]:4d} dfv={best_res[3]:.2f} c={best_res[4]} a={best_res[5]&0xfff:03x}")
        if best_res[1] < 0.25 and best_res[2] <= 5 and best_res[3] < 0.05 and best_res[4] >= tc:
            print("  *** EXACT SUB-0.25u +0f RECONVERGENCE HIT!! ***")
            break

# Test verbatim US replay from rel=371..1359!!
jp_gen.copy_to(st270, g); sj.refresh_base()
for (b, sx, sy) in best_seq: g.step_game(GamePad(b, sx, sy))
print(f"\nAt rel=370: JP pos={tuple(round(v,2) for v in sj.pos)} fv={sj.fvel:.2f} y={sj.yaw} c={sj.coins}")
print(f"   US ref : US pos={tuple(round(v,2) for v in tp)} fv={tfv:.2f} y={tyaw} c={tc}")
entered_volc = None
for r2 in range(TGT_REL + 1, 1365):
    g.step_game(pus[US_L22A1 + r2])
    if sj.level == 22 and sj.area == 2:
        entered_volc = (r2, sj.coins, sj.pos, sj.rng)
        break
print(f"Verbatim tail rel=371..1359 result: entered_volc={entered_volc} (end L{sj.level}A{sj.area} c={sj.coins} pos={tuple(round(v,1) for v in sj.pos)})")
if entered_volc:
    with open(f"{ROOT}/tools/old_star_opt/scout-4/v053_rel370_zero_delta.json", "w") as fp:
        json.dump({"extra": 0, "coins": entered_volc[1], "volc_rel": entered_volc[0], "pads_270_370": best_seq}, fp)
