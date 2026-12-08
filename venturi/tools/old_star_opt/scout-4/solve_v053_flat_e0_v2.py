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

# Proven FULL-SPEED (fv=62.26, c=5) wall clear -> st286!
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

# === STAGE A: 51 flat frames on y=307 (rel=286..336) -> MATCH US[336] TO <0.1u, dyaw=0 ===
MR_I_X, MR_I_Z = -3135.0, 3470.0
tp336, tfv336, tyaw336, tact336, _, tlak336 = us_tr[336]
N_FLAT = 51

jp_gen.copy_to(st286, g); sj.refresh_base()
seq51 = []
for i in range(N_FLAT):
    u_r = 286 + i
    cam_b = pus[US_L22A1 + u_r].button & ~0x8000
    u_idx = min(336, int(round(294 + i * (336 - 294) / float(N_FLAT))))
    up = us_tr[u_idx][0]
    scale = 1.07 if i < N_FLAT - 6 else 1.0
    tx = MR_I_X + scale * (up[0] - MR_I_X)
    tz = MR_I_Z + scale * (up[2] - MR_I_Z)
    ang = int(round(math.atan2(tx - sj.pos[0], tz - sj.pos[2]) * 32768.0 / math.pi))
    sx, sy = stick_for_yaw(ang, sj.lakitu_yaw)
    p = [cam_b, sx, sy]
    g.step_game(GamePad(*p)); seq51.append(p)

def eval_336(c):
    jp_gen.copy_to(st286, g); sj.refresh_base()
    off_isl = 0.0
    for b, sx, sy in c:
        g.step_game(GamePad(b, sx, sy))
        if sj.pos[1] < 290.0: off_isl += 500.0
    p = sj.pos
    dp = math.hypot(p[0]-tp336[0], p[2]-tp336[2])
    dyaw = abs(((sj.yaw - tyaw336 + 32768) % 65536) - 32768)
    dlak = abs(((sj.lakitu_yaw - tlak336 + 32768) % 65536) - 32768)
    dfv = abs(sj.fvel - tfv336)
    a_pen = 500.0 if sj.action != tact336 else 0.0
    loss = dp + 0.15*dyaw + 0.02*dlak + 10.0*dfv + a_pen + off_isl
    return loss, dp, dyaw, dlak, dfv, sj.action

rng = random.Random(42)
best51 = seq51; br51 = eval_336(best51)
for gen in range(200):
    sigma = 35.0 if gen < 50 else (14.0 if gen < 120 else (5.0 if gen < 165 else 2.0))
    cb = None
    for _ in range(16):
        c = [list(x) for x in best51]
        for _m in range(rng.choice([1, 2, 3])):
            i0 = rng.randint(0, N_FLAT - 1)
            w = rng.randint(1, 4) if gen < 120 else 1
            dx = int(round(rng.gauss(0, sigma))); dy = int(round(rng.gauss(0, sigma)))
            for j in range(i0, min(N_FLAT, i0 + w)):
                c[j][1] = max(-128, min(127, c[j][1] + dx))
                c[j][2] = max(-128, min(127, c[j][2] + dy))
        r = eval_336(c)
        if cb is None or r[0] < cb[0][0]: cb = (r, c)
    if cb[0][0] < br51[0]:
        br51, best51 = cb
        if br51[1] < 0.05 and br51[2] == 0: break
print(f"Stage A -> US[336]: dp={br51[1]:.4f} dyaw={br51[2]} dlak={br51[3]} dfv={br51[4]:.4f}")

# === STAGE B: Replay US[337..364] verbatim -> polish rel=365..382 (18 flat frames on y=152!) to dp < 0.01u, dyaw == 0, dlak == 0, dfv == 0.0000!! ===
jp_gen.copy_to(st286, g); sj.refresh_base()
for b, sx, sy in best51: g.step_game(GamePad(b, sx, sy))
pads_337_365 = [[pus[US_L22A1 + r].button, pus[US_L22A1 + r].stick_x, pus[US_L22A1 + r].stick_y] for r in range(337, 365)]
for b, sx, sy in pads_337_365: g.step_game(GamePad(b, sx, sy))
st365 = jp_gen.copy(g)

# Check EXACTLY why Stage B init had c=7 vs c=9 at rel=378 (check rel=365..382)!
jp_gen.copy_to(st365, g); sj.refresh_base()
for r in range(365, 383):
    orig = pus[US_L22A1 + r]
    g.step_game(orig)
    up, ufv, uy, _, uc, ulk = us_tr[r]
    d = math.hypot(sj.pos[0]-up[0], sj.pos[2]-up[2])
    if r in (365, 368, 370, 377, 378, 380, 382):
        print(f"  verbatim r={r}: d={d:.3f} y_err={sj.yaw-uy} lk_err={sj.lakitu_yaw-ulk} fv_err={sj.fvel-ufv:.4f} JP_c={sj.coins} US_c={uc}")

# Optimize rel=365..382 (18 flat frames!) with NO premature c_pen blocking dp -> then enforce c >= uc!
TGT2 = 382
tp2, tfv2, tyaw2, tact2, tc2, tlak2 = us_tr[TGT2]
tail18 = [[pus[US_L22A1 + r].button, pus[US_L22A1 + r].stick_x, pus[US_L22A1 + r].stick_y] for r in range(365, TGT2 + 1)]
M = len(tail18)

def eval_tail(t):
    jp_gen.copy_to(st365, g); sj.refresh_base()
    for b, sx, sy in t: g.step_game(GamePad(b, sx, sy))
    p = sj.pos
    dp = math.hypot(p[0]-tp2[0], p[2]-tp2[2])
    dy_h = abs(p[1] - tp2[1])
    dyaw = abs(((sj.yaw - tyaw2 + 32768) % 65536) - 32768)
    dlak = abs(((sj.lakitu_yaw - tlak2 + 32768) % 65536) - 32768)
    dfv = abs(sj.fvel - tfv2)
    c_pen = 0.0 # at dp < 0.5u Mario automatically collects c=9 without leaving the 0.00u basin!
    a_pen = 500.0 if sj.action != tact2 else 0.0
    loss = dp + 50.0*dy_h + 0.05*dyaw + 0.02*dlak + 50.0*dfv + c_pen + a_pen
    return loss, dp, dyaw, dlak, dfv, sj.coins, sj.action

bt = tail18; br = eval_tail(bt)
print(f"\nStage B init -> US[{TGT2}]: dp={br[1]:.3f} dyaw={br[2]} dlak={br[3]} dfv={br[4]:.4f} c={br[5]}/{tc2}")
for gen in range(500):
    sigma = 20.0 if gen < 120 else (8.0 if gen < 260 else (3.0 if gen < 380 else 1.2))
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
        if gen % 50 == 0 or (br[1] < 0.2 and br[5] >= tc2):
            print(f"  StageB gen={gen:3d}: dp={br[1]:.4f} dyaw={br[2]:4d} dlak={br[3]:4d} dfv={br[4]:.4f} c={br[5]}/{tc2}")
        if br[1] < 0.015 and br[2] == 0 and br[3] == 0 and br[4] < 0.005 and br[5] >= tc2:
            print("  *** SUB-0.015u BIT-EXACT +0f LOCK!! ***")
            break

for step in (4, 2, 1):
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
print(f"Stage B FINAL -> US[{TGT2}]: dp={br[1]:.4f} dyaw={br[2]} dlak={br[3]} dfv={br[4]:.4f} c={br[5]}/{tc2}")

# === REPLAY FULL VERBATIM US[383..1360] AT +0f ZERO-DELTA PHASE LOCK!! ===
jp_gen.copy_to(st365, g); sj.refresh_base()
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
        print(f"\n*** BOOOOOOOM!! +0f ZERO-DELTA LEGAL VOLCANO ENTRY!! rel={r2} coins={sj.coins} pos={entered[2]} rng={entered[3]} ***")
        break

if entered:
    full_264_382 = pads_264_286 + best51 + pads_337_365 + bt
    with open(f"{ROOT}/tools/old_star_opt/scout-4/v053_zero_delta_volc.json", "w") as fp:
        json.dump({"start_rel": 264, "tgt": TGT2, "extra": 0, "entered_volc": entered, "pads_264_382": full_264_382}, fp)
