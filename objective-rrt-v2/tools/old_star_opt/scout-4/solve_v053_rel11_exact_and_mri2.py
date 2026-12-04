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

def sm64_rng(s):
    if s == 0x560a: s = 0
    s0 = (s & 0xff) << 8; s0 = (s0 ^ s) & 0xffff
    s = ((s0 & 0xff) << 8) | ((s0 & 0xff00) >> 8)
    s0 = ((s0 & 0xff) << 1) ^ s; s1 = (s0 >> 1) ^ 0xff80
    if (s0 & 1) == 0: s = 0 if s1 == 0xaa55 else (s1 ^ 0x1ff4)
    else: s = s1 ^ 0x8180
    return s & 0xffff

base_l22 = []
for r in range(1360):
    if 264 <= r <= 382: base_l22.append(GamePad(*lk["pads"][r - 264]))
    elif 685 <= r <= 708: base_l22.append(GamePad(*pab["pads_b"][r - 685]))
    else: base_l22.append(pus[US_L22A1 + r])

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(94526): g.step_game(p53[i])
st94526 = jp_gen.copy(g)
r0 = ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value
# Build seq[0..100] from r0
seq = []
c = r0
for _ in range(100): seq.append(c); c = sm64_rng(c)

# === PART 1: Hit EXACT rel=+11 (seq[73] = 0x1665!) in L6A3 by walking k frames (gentle stick (25, 0) / (-25, 51)) then diving in! ===
star_sel_pads = p53[94614:94659]
print("=== PART 1: DIAL EXACT rel=+11 (0x1665) IN L6A3 ===")
hub11 = None
for stick in [(-15, 30), (20, 0), (-20, 0), (0, -25), (-25, 51), (30, 30), (-30, 30), (-10, 40)]:
    for k in range(1, 16):
        jp_gen.copy_to(st94526, g); sj.refresh_base()
        used = []
        for _ in range(k):
            p = GamePad(0, stick[0], stick[1])
            g.step_game(p); used.append(p)
        # Now replay p53 painting dive (94526..94537) + extra north frames if needed!
        for j in range(25):
            if sj.action == 0x1300 or sj.level == 22: break
            p = p53[94526 + j] if j < 11 else GamePad(0x6000 if j == 12 else 0, -40, 127)
            g.step_game(p); used.append(p)
        if sj.action != 0x1300 and sj.level != 22: continue
        for _ in range(90):
            if sj.level == 22 and sj.area == 2: break
            g.step_game(GamePad(0, 0, 0)); used.append(GamePad(0, 0, 0))
        if sj.level != 22 or sj.area != 2: continue
        for p in star_sel_pads:
            g.step_game(p); used.append(p)
            if sj.level == 22 and sj.area == 1: break
        if sj.level != 22 or sj.area != 1: continue
        g.step_game(GamePad(0, 0, 0)); used.append(GamePad(0, 0, 0))
        extra = (94526 + len(used)) - JP_L22A1
        ra1 = ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value
        idx = seq.index(ra1) if ra1 in seq else -1
        if ra1 == 0x1665:
            print(f"  *** HIT 0x1665 (rel=+11)!! extra=+{extra}f stick={stick} k={k} ***")
            if hub11 is None or extra < hub11[0]:
                hub11 = (extra, [(p.button, p.stick_x, p.stick_y) for p in used])
        elif k in (1, 3, 6, 9, 11, 13) and stick == (-15, 30):
            print(f"  probe stick={stick} k={k:2d}: extra=+{extra:2d}f rng_a1={ra1:#06x} rel={idx-62 if idx>=0 else -999:+d}")

if hub11:
    json.dump({"extra": hub11[0], "start_f": 94526, "rng_a1": 0x1665, "pads": hub11[1]},
              open(f"{ROOT}/tools/old_star_opt/scout-4/v053_hub_rel11.json", "w"))

# === PART 2: On rng_a1 = 0x1665 (87c at +0f!!), solve r=930..985 (+0f lock JP[985]!) to KILL Mr.I #2 (mri2==3)!! ===
print("\n=== PART 2: KILL MR.I #2 (-0x100/f SPIN) AT +0f ON rel=+11 (r=930..985 -> JP[985]) ===")
g2 = jp_gen.create_game(); sj2 = jp_core.FastState(g2, jp_core.JP)
for i in range(JP_L22A1): g2.step_game(p53[i])
ctypes.c_uint16.from_address(sj2.base + jp_core.JP["gRandomSeed16"]).value = 0x1665
for r in range(930): g2.step_game(base_l22[r])
st930 = jp_gen.copy(g2)
c929 = sj2.coins
for r in range(930, 986): g2.step_game(base_l22[r])
t_pos = sj2.pos; t_yaw = sj2.yaw; t_fv = sj2.fvel; t_act = sj2.action; t_c = sj2.coins
t_lak = ctypes.c_int16.from_address(sj2.base + jp_core.JP["gLakituState"] + 0x5c).value

# Remember on rel=+11: r=938 d=167.7 ang=+9772, r=945 d=275.9 ang=-12869, mri2_yaw=-5888..-7680!
# Mario ALREADY crossed mri2_yaw = -6800 at r=942! Why didn't Mr.I #2 enter act=2 at r=942?
# Let's check r=939..945! Maybe mri2 oTimer < 30 or |ang - yaw| jumped over ±0x400 in 1 frame!
jp_gen.copy_to(st930, g2); sj2.refresh_base()
for r in range(930, 950):
    g2.step_game(base_l22[r])
    if 939 <= r <= 946:
        o28 = sj2.base + jp_core.JP["gObjectPool"] + 28 * 0x260
        my = ctypes.c_int32.from_address(o28 + 0xd4).value
        ma = ctypes.c_int32.from_address(o28 + 0x14c).value
        tm = ctypes.c_int32.from_address(o28 + 0x154).value
        ang = int(math.atan2(sj2.pos[0] - 6673, sj2.pos[2] + 3060) * 32768 / math.pi)
        d = math.hypot(sj2.pos[0] - 6673, sj2.pos[2] + 3060)
        print(f"  r={r}: d={d:5.1f} ang={ang:6d} my={my:6d} diff={s16diff(ang,my):+6d} act={ma} oTimer={tm}")

# Optimize r=930..985 (+0f!) with reward for mri2 act==3 AND c >= t_c AND dp -> 0!
N = 985 - 930 + 1
pads = [[base_l22[930 + i].button, base_l22[930 + i].stick_x, base_l22[930 + i].stick_y] for i in range(N)]

def eval_m2(pads):
    jp_gen.copy_to(st930, g2); sj2.refresh_base()
    max_act = 0; max_f108 = 0; min_gaze = 32768
    for k, (b, sx, sy) in enumerate(pads):
        r = 930 + k
        g2.step_game(GamePad(b, sx, sy))
        o28 = sj2.base + jp_core.JP["gObjectPool"] + 28 * 0x260
        ma = ctypes.c_int32.from_address(o28 + 0x14c).value
        if ma > max_act: max_act = ma
        if ma == 2:
            f108 = ctypes.c_int32.from_address(o28 + 0x108).value
            if f108 > max_f108: max_f108 = f108
        elif ma == 1 and 938 <= r <= 955:
            my = ctypes.c_int32.from_address(o28 + 0xd4).value
            ang = int(math.atan2(sj2.pos[0] - 6673, sj2.pos[2] + 3060) * 32768 / math.pi)
            g_diff = abs(s16diff(ang, my))
            if g_diff < min_gaze: min_gaze = g_diff
    p = sj2.pos
    dp = math.sqrt((p[0]-t_pos[0])**2 + (p[1]-t_pos[1])**2 + (p[2]-t_pos[2])**2)
    dy = abs(s16diff(sj2.yaw, t_yaw))
    dfv = abs(sj2.fvel - t_fv)
    lak = ctypes.c_int16.from_address(sj2.base + jp_core.JP["gLakituState"] + 0x5c).value
    dlak = abs(s16diff(lak, t_lak))
    act_pen = 0.0 if (sj2.action & 0xfff) == (t_act & 0xfff) else 5000.0
    c_pen = 0.0 if sj2.coins >= t_c else 300.0 * (t_c - sj2.coins)
    if max_act >= 3: mri_pen = 0.0
    elif max_act == 2: mri_pen = 800.0 - max_f108 * 5.0
    else: mri_pen = 2000.0 + min_gaze * 0.1
    return dp + dy * 0.05 + dfv * 10.0 + dlak * 0.1 + act_pen + c_pen + mri_pen, dp, dy, dfv, sj2.coins, max_act, max_f108

best = eval_m2(pads)
print("Init m2:", best)
t0 = time.time()
for step in [35, 18, 9, 4, 2, 1]:
    for rnd in range(5):
        imp = False
        for idx in range(N):
            for ci in (1, 2):
                orig = pads[idx][ci]
                for delta in (step, -step):
                    nv = max(-128, min(127, orig + delta))
                    if nv == orig: continue
                    pads[idx][ci] = nv
                    res = eval_m2(pads)
                    if res[0] < best[0] - 1e-6:
                        best = res; orig = nv; imp = True
                    else: pads[idx][ci] = orig
        if not imp: break
    print(f"step={step:2d} ({time.time()-t0:.1f}s): dp={best[1]:.4f} dy={best[2]} dfv={best[3]:.4f} c={best[4]}/{t_c} max_act={best[5]} f108={best[6]}")

# Replay to Volcano and check bc@1092!!
jp_gen.copy_to(st930, g2); sj2.refresh_base()
for b, sx, sy in pads: g2.step_game(GamePad(b, sx, sy))
bc1092 = None
for r in range(986, 1360):
    g2.step_game(base_l22[r])
    if r == 1092:
        pool = sj2.base + jp_core.JP["gObjectPool"]
        for i in range(240):
            bo = pool + i * 0x260
            if not ctypes.c_uint16.from_address(bo + 0x74).value: continue
            if not (ctypes.c_uint32.from_address(bo + 0x130).value & 0x10): continue
            ox = ctypes.c_float.from_address(bo + 0xa0).value; oy = ctypes.c_float.from_address(bo + 0xa4).value; oz = ctypes.c_float.from_address(bo + 0xa8).value
            if abs(ox - 6673) < 600 and abs(oz + 3060) < 600:
                bc1092 = (round(ox,1), round(oy,1), round(oz,1))
print(f"FINAL REPLAY on rel=+11 -> L{sj2.level}A{sj2.area} coins={sj2.coins} bc1092={bc1092} pos={tuple(round(v,1) for v in sj2.pos)}")
if best[5] >= 3 and sj2.level == 22 and sj2.area == 2:
    json.dump({"start_rel": 930, "tgt": 985, "pads": pads, "dp": best[1], "coins_end": sj2.coins, "bc1092": bc1092},
              open(f"{ROOT}/tools/old_star_opt/scout-4/v053_rel11_mri2_dead.json", "w"))
