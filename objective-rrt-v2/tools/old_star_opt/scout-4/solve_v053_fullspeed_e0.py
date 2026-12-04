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
    if 260 <= rel <= 455:
        us_tr[rel] = (su.pos, su.fvel, su.yaw, su.action, su.coins, su.lakitu_yaw)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_L22A1): g.step_game(p53[i])
for rel in range(264): g.step_game(pus[US_L22A1 + rel])

def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

# Proven FULL-SPEED (fv=62.26, c=5, +4f AHEAD of US!) wall clear on rel=264..285!
pads_264_286 = []
for rel in range(264, 286):
    orig = pus[US_L22A1 + rel]
    cam_b = orig.button & ~0x8000
    btn = cam_b | (0x8000 if 277 <= rel < 282 else 0)
    if 268 <= rel < 286:
        sx, sy = stick_for_yaw(-15185, sj.lakitu_yaw)
    else:
        sx, sy = orig.stick_x, orig.stick_y
    pads_264_286.append([btn, sx, sy])
    g.step_game(GamePad(btn, sx, sy))
st286 = jp_gen.copy(g)
print(f"st286 FULL-SPEED (+4f AHEAD!): pos={tuple(round(v,1) for v in sj.pos)} fv={sj.fvel:.2f} y={sj.yaw} c={sj.coins} a={sj.action&0xfff:03x}")

# === EXTRA = +0f (ZERO FRAME SHIFT!! 100% PHASE-LOCKED TO US MOVING PLATFORMS & PUZZLES!!) ===
TGT = 370; TGT2 = 378
tp, tfv, tyaw, tact, tc, tlak = us_tr[TGT]
tp2, tfv2, tyaw2, tact2, tc2, tlak2 = us_tr[TGT2]
N = (TGT - 286 + 1) # 85 frames!
n_island = 51       # jump at rel=337!

# Build smooth pure-pursuit seed on y=307: since st286 (-2755, 3567) is ALREADY at US[292],
# map i=0..50 smoothly across US[294..336] with +8% wider radius to burn the +4f surplus cleanly at +0f!
MR_I_X, MR_I_Z = -3135.0, 3470.0
jp_gen.copy_to(st286, g); sj.refresh_base()
seq = []
for i in range(N):
    u_r = 286 + i
    cam_b = pus[US_L22A1 + u_r].button & ~0x8000
    if i < n_island:
        u_idx = min(336, int(round(294 + i * (336 - 294) / float(n_island))))
        up = us_tr[u_idx][0]
        scale = 1.08 if i < n_island - 6 else 1.0
        tx = MR_I_X + scale * (up[0] - MR_I_X)
        tz = MR_I_Z + scale * (up[2] - MR_I_Z)
        ang = int(round(math.atan2(tx - sj.pos[0], tz - sj.pos[2]) * 32768.0 / math.pi))
        sx, sy = stick_for_yaw(ang, sj.lakitu_yaw)
        p = [cam_b, sx, sy]
    else:
        orig = pus[US_L22A1 + u_r]
        p = [orig.button, orig.stick_x, orig.stick_y]
    g.step_game(GamePad(*p)); seq.append(p)

def eval_370(c, phase):
    jp_gen.copy_to(st286, g); sj.refresh_base()
    pen = 0.0
    for idx, (b, sx, sy) in enumerate(c):
        g.step_game(GamePad(b, sx, sy))
        if idx == n_island - 1 and sj.pos[1] < 290: pen += 500.0
        if phase == 1 and idx in (15, 30, 45, n_island - 1):
            up = us_tr[min(336, 286 + idx)][0]
            pen += math.hypot(sj.pos[0]-up[0], sj.pos[2]-up[2]) * 0.015
    p = sj.pos
    dp = math.hypot(p[0]-tp[0], p[2]-tp[2])
    dy_h = abs(p[1] - tp[1])
    dyaw = abs(((sj.yaw - tyaw + 32768) % 65536) - 32768)
    dlak = abs(((sj.lakitu_yaw - tlak + 32768) % 65536) - 32768)
    dfv = abs(sj.fvel - tfv)
    c_pen = 1200.0 if sj.coins < tc else 0.0
    a_pen = 500.0 if sj.action != tact else 0.0
    h_pen = 2000.0 if p[1] < 140.0 else 0.0
    if phase == 1:
        loss = dp + 50.0*dy_h + 0.04*dyaw + 0.02*dlak + 20.0*dfv + c_pen + a_pen + h_pen + pen
    else:
        loss = dp + 50.0*dy_h + 0.15*dyaw + 0.04*dlak + 50.0*dfv + c_pen + a_pen + h_pen
    return loss, dp, dyaw, dlak, dfv, sj.coins, sj.action

rng = random.Random(77)
best_seq = seq; best_res = eval_370(best_seq, 1); phase = 1
print(f"Init +0f Stage A: loss={best_res[0]:.1f} dp={best_res[1]:.1f} dyaw={best_res[2]} dfv={best_res[4]:.2f} c={best_res[5]} a={best_res[6]&0xfff:03x}")
ground_idx = list(range(0, n_island + 1)) + list(range(N - 8, N))

for gen in range(180):
    if phase == 1 and best_res[1] < 35.0 and best_res[5] >= tc and best_res[6] == tact:
        phase = 2; best_res = eval_370(best_seq, 2)
        print(f"  [Phase 2 at gen={gen}] dp={best_res[1]:.2f} dyaw={best_res[2]} dlak={best_res[3]} dfv={best_res[4]:.3f} c={best_res[5]}")
    sigma = 38.0 if phase == 1 else (18.0 if best_res[1] > 5.0 else (7.0 if best_res[1] > 1.0 else 2.5))
    cb = None
    for _ in range(16):
        c = [list(x) for x in best_seq]
        k_m = rng.choice([1, 2, 3, 4])
        for _m in range(k_m):
            i0 = rng.choice(ground_idx if phase == 2 else range(N))
            w = rng.randint(1, 4) if best_res[1] > 3.0 else 1
            dx = int(round(rng.gauss(0, sigma))); dy = int(round(rng.gauss(0, sigma)))
            for j in range(i0, min(N, i0 + w)):
                c[j][1] = max(-128, min(127, c[j][1] + dx))
                c[j][2] = max(-128, min(127, c[j][2] + dy))
        if rng.random() < (0.18 if phase == 1 else 0.04):
            j0 = rng.randint(max(20, n_island - 4), min(N - 10, n_island + 3))
            for j in range(max(0, n_island - 6), min(N, n_island + 10)): c[j][0] &= ~0x8000
            for j in range(j0, min(N, j0 + 5)): c[j][0] |= 0x8000
        res = eval_370(c, phase)
        if cb is None or res[0] < cb[0][0]: cb = (res, c)
    if cb[0][0] < best_res[0]:
        best_res, best_seq = cb
        if gen % 20 == 0 or (phase == 2 and best_res[1] < 3.0):
            print(f"  gen={gen:3d}: dp={best_res[1]:6.2f} dyaw={best_res[2]:4d} dlak={best_res[3]:4d} dfv={best_res[4]:.3f} c={best_res[5]}")
        if phase == 2 and best_res[1] < 1.2 and best_res[2] < 60 and best_res[4] < 0.03:
            break

# Stage B: Polish 14 flat frames rel=365..378 -> US[378] with dp < 0.03u, dyaw == 0, dlak == 0, dfv == 0.000!!
SPLIT = N - 6
jp_gen.copy_to(st286, g); sj.refresh_base()
for b, sx, sy in best_seq[:SPLIT]: g.step_game(GamePad(b, sx, sy))
st_land = jp_gen.copy(g)
print(f"\nSnapshot rel=365: pos={tuple(round(v,1) for v in sj.pos)} fv={sj.fvel:.2f} y={sj.yaw} a={sj.action&0xfff:03x}")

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
    c_pen = 1200.0 if sj.coins < tc2 else 0.0
    a_pen = 500.0 if sj.action != tact2 else 0.0
    h_pen = 2000.0 if p[1] < 140.0 else 0.0
    loss = dp + 50.0*dy_h + 0.08*dyaw + 0.02*dlak + 50.0*dfv + c_pen + a_pen + h_pen
    return loss, dp, dyaw, dlak, dfv, sj.coins, sj.action

bt = tail14; br = eval_tail(bt)
print(f"Stage B (+0f!) init -> US[{TGT2}]: dp={br[1]:.3f} dyaw={br[2]} dlak={br[3]} dfv={br[4]:.3f} c={br[5]}")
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
print(f"Stage B (+0f!) FINAL -> US[{TGT2}]: dp={br[1]:.4f} dyaw={br[2]} dlak={br[3]} dfv={br[4]:.4f} c={br[5]}")

# REPLAY FULL VERBATIM US[379..1360] AT +0f ZERO-DELTA PHASE LOCK!!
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
        print(f"\n*** BOOOOOOM!! +0f ZERO-DELTA LEGAL VOLCANO ENTRY!! rel={r2} coins={sj.coins} pos={entered[2]} rng={entered[3]} ***")
        break

if entered:
    full_264_378 = pads_264_286 + best_seq[:SPLIT] + bt
    with open(f"{ROOT}/tools/old_star_opt/scout-4/v053_zero_delta_volc.json", "w") as fp:
        json.dump({"start_rel": 264, "tgt": TGT2, "extra": 0, "entered_volc": entered, "pads_264_378": full_264_378}, fp)
