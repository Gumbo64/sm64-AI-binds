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

# === STAGE A: 51 flat frames on y=307 (rel=286..336) -> MATCH US[336] + tight circle so Mr. I #1 spins & dies at r=488..494!! ===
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
    scale = 1.03 if i < N_FLAT - 6 else 1.0 # tighter than 1.07 so Mr. I #1 still dies!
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
    return dp + 0.15*dyaw + 0.02*dlak + 10.0*dfv + a_pen + off_isl, dp, dyaw, dlak, dfv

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

# === STAGE B: Polish rel=365..375 (11 flat frames -> BEFORE Red Coin #2 at 377!!) to dp < 0.02u, dyaw == 0, dlak == 0, dfv == 0.0000!! ===
jp_gen.copy_to(st286, g); sj.refresh_base()
for b, sx, sy in best51: g.step_game(GamePad(b, sx, sy))
pads_337_365 = [[pus[US_L22A1 + r].button, pus[US_L22A1 + r].stick_x, pus[US_L22A1 + r].stick_y] for r in range(337, 365)]
for b, sx, sy in pads_337_365: g.step_game(GamePad(b, sx, sy))
st365 = jp_gen.copy(g)

TGT2 = 375
tp2, tfv2, tyaw2, tact2, tc2, tlak2 = us_tr[TGT2]
tail11 = [[pus[US_L22A1 + r].button, pus[US_L22A1 + r].stick_x, pus[US_L22A1 + r].stick_y] for r in range(365, TGT2 + 1)]
M = len(tail11)

def eval_tail(t):
    jp_gen.copy_to(st365, g); sj.refresh_base()
    for b, sx, sy in t: g.step_game(GamePad(b, sx, sy))
    p = sj.pos
    dp = math.hypot(p[0]-tp2[0], p[2]-tp2[2])
    dy_h = abs(p[1] - tp2[1])
    dyaw = abs(((sj.yaw - tyaw2 + 32768) % 65536) - 32768)
    dlak = abs(((sj.lakitu_yaw - tlak2 + 32768) % 65536) - 32768)
    dfv = abs(sj.fvel - tfv2)
    a_pen = 500.0 if sj.action != tact2 else 0.0
    return dp + 50.0*dy_h + 0.05*dyaw + 0.02*dlak + 50.0*dfv + a_pen, dp, dyaw, dlak, dfv, sj.coins

bt = tail11; br = eval_tail(bt)
for gen in range(450):
    sigma = 20.0 if gen < 100 else (8.0 if gen < 240 else (3.0 if gen < 360 else 1.2))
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
        if br[1] < 0.015 and br[2] == 0 and br[3] == 0: break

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

# Replay FULL verbatim US[376..1360] and print EXACT frame where any drift > 1u happens!
jp_gen.copy_to(st365, g); sj.refresh_base()
for b, sx, sy in bt: g.step_game(GamePad(b, sx, sy))
gu2 = us_gen.create_game(); su2 = jp_core.FastState(gu2, jp_core.US)
for i in range(US_L22A1 + TGT2 + 1): gu2.step_game(pus[i])
entered = None; first_div = None
for r2 in range(TGT2 + 1, 1365):
    pad = pus[US_L22A1 + r2]
    g.step_game(pad); gu2.step_game(pad)
    d = math.sqrt(sum((a-b)**2 for a,b in zip(sj.pos, su2.pos)))
    if d > 1.0 and first_div is None:
        first_div = r2
    if first_div is not None and r2 <= first_div + 12:
        print(f"  DIV r={r2:4d}: d={d:6.2f} JP=({sj.pos[0]:7.1f},{sj.pos[1]:5.1f},{sj.pos[2]:7.1f},fv={sj.fvel:5.2f},y={sj.yaw:6d},a={sj.action&0xfff:03x},c={sj.coins:2d}) US=({su2.pos[0]:7.1f},{su2.pos[1]:5.1f},{su2.pos[2]:7.1f},fv={su2.fvel:5.2f},y={su2.yaw:6d},a={su2.action&0xfff:03x},c={su2.coins:2d})")
    if r2 % 100 == 0:
        print(f"  tail r={r2:4d}: d={d:6.2f} c={sj.coins:2d} (US={su2.coins:2d})")
    if sj.level == 22 and sj.area == 2:
        entered = (r2, sj.coins, tuple(round(v,1) for v in sj.pos), hex(sj.rng))
        print(f"\n*** BOOOOOOM!! +0f ZERO-DELTA LEGAL VOLCANO ENTRY!! rel={r2} coins={sj.coins} (US=92) pos={entered[2]} rng={entered[3]} ***")
        break

full_264_375 = pads_264_286 + best51 + pads_337_365 + bt
with open(f"{ROOT}/tools/old_star_opt/scout-4/v053_e0_r375.json", "w") as fp:
    json.dump({"start_rel": 264, "tgt": TGT2, "extra": 0, "entered_volc": entered, "first_div": first_div, "pads_264_375": full_264_375}, fp)
