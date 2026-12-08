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
for rel in range(460):
    gu.step_game(pus[US_L22A1 + rel])
    if 270 <= rel <= 455:
        us_tr[rel] = (su.pos, su.fvel, su.yaw, su.action, su.coins, su.lakitu_yaw)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_L22A1): g.step_game(p53[i])
for rel in range(270): g.step_game(pus[US_L22A1 + rel])
st270 = jp_gen.copy(g)

# === EXACT +0f SEED FROM task-1852 (which hit dp=23.5u, dyaw=1, dfv=0.01, c=7 in 80 gens!) ===
TGT = 370
tp, tfv, tyaw, tact, tc, tlak = us_tr[TGT]

def make_seed():
    seq = []
    for r in range(270, TGT + 1):
        orig = pus[US_L22A1 + r]
        btn = orig.button
        if 275 <= r <= 284:
            btn = (btn & ~0x8000) | (0x8000 if 278 <= r < 283 else 0)
        seq.append([btn, orig.stick_x, orig.stick_y])
    return seq

def eval_370(c, use_wp):
    jp_gen.copy_to(st270, g); sj.refresh_base()
    wp = 0.0
    for idx, (b, sx, sy) in enumerate(c):
        g.step_game(GamePad(b, sx, sy))
        r = 270 + idx
        if use_wp and r in (295, 305, 315, 325, 335, 355):
            up = us_tr[r][0]
            wp += math.hypot(sj.pos[0]-up[0], sj.pos[2]-up[2]) * 0.01
    p = sj.pos
    dp = math.hypot(p[0]-tp[0], p[2]-tp[2])
    dy_h = abs(p[1] - tp[1])
    dyaw = abs(((sj.yaw - tyaw + 32768) % 65536) - 32768)
    dlak = abs(((sj.lakitu_yaw - tlak + 32768) % 65536) - 32768)
    dfv = abs(sj.fvel - tfv)
    c_pen = 1500.0 if sj.coins < tc else 0.0
    a_pen = 500.0 if sj.action != tact else 0.0
    h_pen = 2000.0 if p[1] < 140.0 else 0.0
    loss = dp + 50.0*dy_h + 0.05*dyaw + 0.02*dlak + 15.0*dfv + c_pen + a_pen + h_pen + wp
    return loss, dp, dyaw, dlak, dfv, sj.coins, sj.action

rng = random.Random(42)
best_seq = make_seed()
N = len(best_seq)
best_res = eval_370(best_seq, True)
print(f"Init +0f (task-1852 exact seed): loss={best_res[0]:.1f} dp={best_res[1]:.1f} c={best_res[5]}")

phase = 1
for gen in range(220):
    if phase == 1 and best_res[1] < 35.0 and best_res[5] >= tc and best_res[6] == tact:
        phase = 2; best_res = eval_370(best_seq, False)
        print(f"  [Phase 2 at gen={gen}] dp={best_res[1]:.2f} dyaw={best_res[2]} dlak={best_res[3]} dfv={best_res[4]:.3f} c={best_res[5]}")
    sigma = 40.0 if gen < 60 else (18.0 if gen < 140 else 6.0)
    cb = None
    for _ in range(16):
        c = [list(x) for x in best_seq]
        k_m = rng.choice([1, 2, 4, 8]) if phase == 1 else rng.choice([1, 2, 3])
        for _m in range(k_m):
            i0 = rng.randint(5, N - 1)
            w = rng.randint(1, 6) if phase == 1 else rng.randint(1, 3)
            dx = int(round(rng.gauss(0, sigma))); dy = int(round(rng.gauss(0, sigma)))
            for j in range(i0, min(N, i0 + w)):
                c[j][1] = max(-128, min(127, c[j][1] + dx))
                c[j][2] = max(-128, min(127, c[j][2] + dy))
        if phase == 1 and rng.random() < 0.15:
            j0 = rng.randint(64, 70)
            for j in range(63, 76): c[j][0] &= ~0x8000
            for j in range(j0, min(N, j0 + 5)): c[j][0] |= 0x8000
        res = eval_370(c, phase == 1)
        if cb is None or res[0] < cb[0][0]: cb = (res, c)
    if cb[0][0] < best_res[0]:
        best_res, best_seq = cb
        if gen % 20 == 0 or (phase == 2 and best_res[1] < 10.0):
            print(f"  gen={gen:3d}: dp={best_res[1]:6.2f} dyaw={best_res[2]:4d} dlak={best_res[3]:4d} dfv={best_res[4]:.3f} c={best_res[5]}")
        if phase == 2 and best_res[1] < 3.0 and best_res[2] < 80 and best_res[4] < 0.05:
            break

# Stage B: Snapshot at SPLIT = N - 6 (rel=365 landing on y=152!), polish 14 flat frames to US[378] to dp < 0.05u, dyaw == 0!!
SPLIT = N - 6
jp_gen.copy_to(st270, g); sj.refresh_base()
for b, sx, sy in best_seq[:SPLIT]: g.step_game(GamePad(b, sx, sy))
st_land = jp_gen.copy(g)
print(f"\nSnapshot rel=365: pos={tuple(round(v,1) for v in sj.pos)} fv={sj.fvel:.2f} y={sj.yaw} a={sj.action&0xfff:03x}")

TGT2 = 378
tp2, tfv2, tyaw2, tact2, tc2, tlak2 = us_tr[TGT2]
tail14 = [list(x) for x in best_seq[SPLIT:]] + [[pus[US_L22A1 + r].button, pus[US_L22A1 + r].stick_x, pus[US_L22A1 + r].stick_y] for r in range(371, TGT2 + 1)]
M = len(tail14)

def eval_tail(t):
    jp_gen.copy_to(st_land, g); sj.refresh_base()
    for b, sx, sy in t: g.step_game(GamePad(b, sx, sy))
    p = sj.pos
    dp = math.hypot(p[0]-tp2[0], p[2]-tp2[2])
    dy_h = abs(p[1] - tp2[1])
    dyaw = abs(((sj.yaw - tyaw2 + 32768) % 65536) - 32768)
    dlak = abs(((sj.lakitu_yaw - tlak2 + 32768) % 65536) - 32768)
    dfv = abs(sj.fvel - tfv2)
    c_pen = 1500.0 if sj.coins < tc2 else 0.0
    a_pen = 500.0 if sj.action != tact2 else 0.0
    h_pen = 2000.0 if p[1] < 140.0 else 0.0
    loss = dp + 50.0*dy_h + 0.08*dyaw + 0.02*dlak + 50.0*dfv + c_pen + a_pen + h_pen
    return loss, dp, dyaw, dlak, dfv, sj.coins, sj.action

bt = tail14; br = eval_tail(bt)
print(f"Stage B (+0f) init -> US[{TGT2}]: dp={br[1]:.3f} dyaw={br[2]} dlak={br[3]} dfv={br[4]:.3f} c={br[5]}")
for gen in range(400):
    sigma = 25.0 if gen < 80 else (10.0 if gen < 200 else (4.0 if gen < 300 else 1.5))
    cb = None
    for _ in range(20):
        c = [list(x) for x in bt]
        for _m in range(rng.choice([1, 2, 3])):
            i0 = rng.randint(0, M - 1)
            c[i0][1] = max(-128, min(127, c[i0][1] + int(round(rng.gauss(0, sigma)))))
            c[i0][2] = max(-128, min(127, c[i0][2] + int(round(rng.gauss(0, sigma)))))
        r = eval_tail(c)
        if cb is None or r[0] < cb[0][0]: cb = (r, c)
    if cb[0][0] < br[0]:
        br, bt = cb
        if br[1] < 0.02 and br[2] == 0 and br[4] < 0.01: break

for step in (6, 2, 1):
    for _p in range(4):
        imp = False
        for i in range(M):
            for ch in (1, 2):
                for d in (step, -step):
                    nv = max(-128, min(127, bt[i][ch] + d))
                    if nv == bt[i][ch]: continue
                    c = [list(x) for x in bt]; c[i][ch] = nv
                    r = eval_tail(c)
                    if r[0] < br[0] - 1e-6:
                        br, bt = r, c; imp = True; break
        if not imp: break
print(f"Stage B (+0f) FINAL -> US[{TGT2}]: dp={br[1]:.4f} dyaw={br[2]} dlak={br[3]} dfv={br[4]:.4f} c={br[5]}")

# NOW REPLAY FULL VERBATIM US[379..1360] AT +0f PHASE LOCK!!
jp_gen.copy_to(st_land, g); sj.refresh_base()
for b, sx, sy in bt: g.step_game(GamePad(b, sx, sy))
gu2 = us_gen.create_game(); su2 = jp_core.FastState(gu2, jp_core.US)
for i in range(US_L22A1 + TGT2 + 1): gu2.step_game(pus[i])
entered = None
for r2 in range(TGT2 + 1, 1365):
    pad = pus[US_L22A1 + r2]
    g.step_game(pad); gu2.step_game(pad)
    d = math.sqrt(sum((a-b)**2 for a,b in zip(sj.pos, su2.pos)))
    if r2 % 100 == 0 or (r2 >= 1345 and r2 % 5 == 0):
        print(f"  tail r={r2:4d}: d={d:6.2f} JP=({sj.pos[0]:7.1f},{sj.pos[1]:5.1f},{sj.pos[2]:7.1f},fv={sj.fvel:5.2f},y={sj.yaw:6d},c={sj.coins:2d}) US=({su2.pos[0]:7.1f},{su2.pos[1]:5.1f},{su2.pos[2]:7.1f},fv={su2.fvel:5.2f},y={su2.yaw:6d},c={su2.coins:2d})")
    if sj.level == 22 and sj.area == 2:
        entered = (r2, sj.coins, tuple(round(v,1) for v in sj.pos), hex(sj.rng))
        print(f"\n*** BOOOOOM!! +0f ZERO-DELTA LEGAL VOLCANO ENTRY!! rel={r2} coins={sj.coins} pos={entered[2]} rng={entered[3]} ***")
        break

if entered:
    full_270_378 = best_seq[:SPLIT] + bt
    with open(f"{ROOT}/tools/old_star_opt/scout-4/v053_rel378_volc_e0.json", "w") as fp:
        json.dump({"extra": 0, "tgt": TGT2, "entered_volc": entered, "pads_270_378": full_270_378}, fp)
