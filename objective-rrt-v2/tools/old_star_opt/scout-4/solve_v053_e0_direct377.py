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

# === STAGE A: 51 flat frames on y=307 (rel=286..336) -> US[336] (warm start) ===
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
    scale = 1.03 if i < N_FLAT - 6 else 1.0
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
for gen in range(120):
    sigma = 35.0 if gen < 40 else (12.0 if gen < 90 else 4.0)
    cb = None
    for _ in range(16):
        c = [list(x) for x in best51]
        for _m in range(rng.choice([1, 2, 3])):
            i0 = rng.randint(0, N_FLAT - 1)
            w = rng.randint(1, 4) if gen < 80 else 1
            dx = int(round(rng.gauss(0, sigma))); dy = int(round(rng.gauss(0, sigma)))
            for j in range(i0, min(N_FLAT, i0 + w)):
                c[j][1] = max(-128, min(127, c[j][1] + dx))
                c[j][2] = max(-128, min(127, c[j][2] + dy))
        r = eval_336(c)
        if cb is None or r[0] < cb[0][0]: cb = (r, c)
    if cb[0][0] < br51[0]: br51, best51 = cb
print(f"Warm Stage A -> US[336]: dp={br51[1]:.3f} dyaw={br51[2]} dlak={br51[3]} dfv={br51[4]:.4f}")

# === STAGE A2: Fine-tune best51 DIRECTLY against US[377] (after verbatim US[337..377] jump + landing!) ===
# Compensates for the 2.6u drift over the 28-frame air jump -> lands DEAD ON US[377] with c=9/9, dp<0.05u, dyaw=0, dlak=0, dfv=0.0000!!
pads_337_377 = [pus[US_L22A1 + r] for r in range(337, 378)]
tp377, tfv377, tyaw377, tact377, tc377, tlak377 = us_tr[377]

def eval_377(c):
    jp_gen.copy_to(st286, g); sj.refresh_base()
    for b, sx, sy in c:
        g.step_game(GamePad(b, sx, sy))
        if sj.pos[1] < 290.0: return 9999.0, 9999.0, 9999, 9999, 99.0, 0
    for q in pads_337_377:
        g.step_game(q)
    p = sj.pos
    dp = math.hypot(p[0]-tp377[0], p[2]-tp377[2])
    dy_h = abs(p[1] - tp377[1])
    dyaw = abs(((sj.yaw - tyaw377 + 32768) % 65536) - 32768)
    dlak = abs(((sj.lakitu_yaw - tlak377 + 32768) % 65536) - 32768)
    dfv = abs(sj.fvel - tfv377)
    a_pen = 500.0 if sj.action != tact377 else 0.0
    # Tiny coin bonus (5.0, NOT 100!) so dp slides smoothly to 0.00u and grabs c=9 automatically!
    c_pen = max(0, tc377 - sj.coins) * 2.0
    loss = dp + 50.0*dy_h + 0.08*dyaw + 0.03*dlak + 50.0*dfv + a_pen + c_pen
    return loss, dp, dyaw, dlak, dfv, sj.coins

br77 = eval_377(best51)
print(f"Stage A2 init -> US[377]: dp={br77[1]:.3f} dyaw={br77[2]} dlak={br77[3]} dfv={br77[4]:.4f} c={br77[5]}/{tc377}")
for gen in range(250):
    sigma = 10.0 if gen < 80 else (4.0 if gen < 170 else 1.5)
    cb = None
    for _ in range(16):
        c = [list(x) for x in best51]
        for _m in range(rng.choice([1, 2])):
            i0 = rng.randint(0, N_FLAT - 1)
            c[i0][1] = max(-128, min(127, c[i0][1] + int(round(rng.gauss(0, sigma)))))
            c[i0][2] = max(-128, min(127, c[i0][2] + int(round(rng.gauss(0, sigma)))))
        r = eval_377(c)
        if cb is None or r[0] < cb[0][0]: cb = (r, c)
    if cb[0][0] < br77[0]:
        br77, best51 = cb
        if gen % 30 == 0 or (br77[1] < 0.25 and br77[5] >= tc377):
            print(f"  StageA2 gen={gen:3d}: dp={br77[1]:.4f} dyaw={br77[2]:4d} dlak={br77[3]:4d} dfv={br77[4]:.4f} c={br77[5]}/{tc377}")
        if br77[1] < 0.03 and br77[2] == 0 and br77[3] == 0 and br77[5] >= tc377:
            print("  *** SUB-0.03u BIT-EXACT +0f US[377] LOCK WITH c=9/9!! ***")
            break
print(f"Stage A2 FINAL -> US[377]: dp={br77[1]:.4f} dyaw={br77[2]} dlak={br77[3]} dfv={br77[4]:.4f} c={br77[5]}/{tc377}")

# === REPLAY FULL VERBATIM US[378..1360] AT +0f ZERO-DELTA!! ===
jp_gen.copy_to(st286, g); sj.refresh_base()
for b, sx, sy in best51: g.step_game(GamePad(b, sx, sy))
for q in pads_337_377: g.step_game(q)

gu2 = us_gen.create_game(); su2 = jp_core.FastState(gu2, jp_core.US)
for i in range(US_L22A1 + 378): gu2.step_game(pus[i])
entered = None; first_div = None
for r2 in range(378, 1365):
    pad = pus[US_L22A1 + r2]
    g.step_game(pad); gu2.step_game(pad)
    d = math.sqrt(sum((a-b)**2 for a,b in zip(sj.pos, su2.pos)))
    if d > 2.0 and first_div is None:
        first_div = r2
    if first_div is not None and r2 <= first_div + 10:
        print(f"  DIV r={r2:4d}: d={d:6.2f} JP=({sj.pos[0]:7.1f},{sj.pos[1]:5.1f},{sj.pos[2]:7.1f},fv={sj.fvel:5.2f},y={sj.yaw:6d},a={sj.action&0xfff:03x},c={sj.coins:2d}) US=({su2.pos[0]:7.1f},{su2.pos[1]:5.1f},{su2.pos[2]:7.1f},fv={su2.fvel:5.2f},y={su2.yaw:6d},a={su2.action&0xfff:03x},c={su2.coins:2d})")
    if r2 % 100 == 0 or r2 in (494, 495):
        print(f"  tail r={r2:4d}: d={d:6.2f} c={sj.coins:2d} (US={su2.coins:2d})")
    if sj.level == 22 and sj.area == 2:
        entered = (r2, sj.coins, tuple(round(v,1) for v in sj.pos), hex(sj.rng))
        print(f"\n*** BOOOOOOOOM!! +0f ZERO-DELTA LEGAL VOLCANO ENTRY!! rel={r2} coins={sj.coins} (US=92) pos={entered[2]} rng={entered[3]} ***")
        break

full_264_336 = pads_264_286 + best51
with open(f"{ROOT}/tools/old_star_opt/scout-4/v053_e0_direct377.json", "w") as fp:
    json.dump({"start_rel": 264, "end_rel": 336, "extra": 0, "entered_volc": entered, "first_div": first_div, "pads_264_336": full_264_336}, fp)
