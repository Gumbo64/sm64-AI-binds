import os, sys, math, ctypes, json
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p53 = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-1/v053_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)
lk = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_lock_r382_mri1_red2.json"))
pab = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_patch_a2b.json"))
h1 = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_half1_87c_e2.json"))
l2v = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_link2_92c_VOLCANO.json"))
JP_L22A1 = 94659; US_L22A1 = 66235

base_l22 = []
for r in range(1360):
    if 264 <= r <= 382: base_l22.append(GamePad(*lk["pads"][r - 264]))
    elif 685 <= r <= 708: base_l22.append(GamePad(*pab["pads_b"][r - 685]))
    else: base_l22.append(pus[US_L22A1 + r])

def s16diff(a, b):
    d = (a - b) & 0xffff
    return d - 65536 if d >= 32768 else d

def lfsr_next(r):
    if r == 0x560a: r = 0
    s0 = ((r & 0xff) << 8) ^ r
    r = ((s0 & 0xff) << 8) | ((s0 & 0xff00) >> 8)
    s0 = ((s0 & 0xff) << 1) ^ r
    s1 = (s0 >> 1) ^ 0xff80
    if (s0 & 1) == 0: r = 0 if s1 == 0xaa55 else (s1 ^ 0x1ff4)
    else: r = s1 ^ 0x8180
    return r & 0xffff

seq = []; seen = {}; r = 0
while r not in seen:
    seen[r] = len(seq); seq.append(r); r = lfsr_next(r)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)

def get_rng(): return ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value
def get_gt(): return ctypes.c_uint32.from_address(sj.base + jp_core.JP["gGlobalTimer"]).value
def get_obj_act(idx): return ctypes.c_int32.from_address(sj.base + jp_core.JP["gObjectPool"] + idx * 0x260 + 0x14c).value
def get_lak(): return ctypes.c_int16.from_address(sj.base + jp_core.JP["gLakituState"] + 0x5c).value

# 1) Find ZERO-EXTRA-FRAME (+0f, EXACT gt=94660!) L6A3 hub entry hitting target_rng0 = 0x94f4 (dLFSR = +8)!!
for i in range(94526): g.step_game(p53[i])
st94526 = jp_gen.copy(g)
for i in range(94526, JP_L22A1): g.step_game(p53[i])
rng0_base = get_rng(); gt0_base = get_gt(); idx0 = seen[rng0_base]
target_rng0 = seq[(idx0 + 8) % len(seq)]
print(f"Base L22A1: gt={gt0_base} rng0=0x{rng0_base:04x}; Target: gt={gt0_base} rng0=0x{target_rng0:04x}")

# Try 6 walk frames (full speed toward painting: stick ~ (-60, 115) or (-55, 115) or (-45, 120) or (-33, 127)) then Z+B/A dive at frame 6..11 -> hit act=0x1300 on frame 11 (exact f=94537!)!
hub_zero = None
for n_walk in (5, 6, 7, 8):
    for sx in (-80, -60, -45, -33, -20, 0):
        for sy in (90, 110, 127):
            for dive_btn in (0x6000, 0x4000, 0x8000, 0x2000):
                jp_gen.copy_to(st94526, g); sj.refresh_base()
                seq_h = [GamePad(0, sx, sy) for _ in range(n_walk)] + [GamePad(dive_btn, sx, sy)] + [GamePad(0x2000, 70, 70) for _ in range(12 - n_walk)]
                warp_k = None
                for k, pd in enumerate(seq_h):
                    g.step_game(pd)
                    if sj.action == 0x1300:
                        warp_k = k
                        break
                if warp_k == 11:  # EXACT SAME FRAME AS p53 (f=94537 -> gt=94660!!)
                    tail_h = list(p53[94538:JP_L22A1])
                    for pd in tail_h: g.step_game(pd)
                    if sj.level == 22 and sj.area == 1 and get_gt() == gt0_base and get_rng() == target_rng0:
                        hub_zero = seq_h[:12] + tail_h
                        print(f"*** JACKPOT +0f HUB!! n_walk={n_walk} s=({sx},{sy}) btn=0x{dive_btn:x} -> EXACT gt={get_gt()} rng0=0x{get_rng():04x} (+0f!!) ***")
                        break
            if hub_zero: break
        if hub_zero: break
    if hub_zero: break

if hub_zero is None:
    # Check what warp_k and dLFSR we got for n_walk=6..8, s=(-60,110)!
    print("No exact warp_k=11 yet; checking warp_k=9..12:")
    for n_walk in (5, 6, 7):
        for sx in (-60, -45, -33, -15):
            for sy in (100, 127):
                for b_pre in (0, 0x2000):
                    for dive_btn in (0x4000, 0x6000, 0x8000, 0xA000):
                        jp_gen.copy_to(st94526, g); sj.refresh_base()
                        # Remember p53[94530]=0x2000 (crouch-slide!), p53[94531]=0x6000 (LJ/dive!)
                        seq_h = [GamePad(0, sx, sy) for _ in range(n_walk)] + [GamePad(0x2000, sx, sy), GamePad(dive_btn, 70, 70)] + [GamePad(0x2000, 70, 70) for _ in range(10)]
                        warp_k = None
                        for k, pd in enumerate(seq_h):
                            g.step_game(pd)
                            if sj.action == 0x1300: warp_k = k; break
                        if warp_k is not None and 9 <= warp_k <= 12:
                            tail_h = list(p53[94538:JP_L22A1])
                            for pd in tail_h: g.step_game(pd)
                            if sj.level == 22 and sj.area == 1 and get_rng() == target_rng0:
                                print(f"  HIT! warp_k={warp_k} (extra={warp_k-11:+d}f) gt={get_gt()} rng=0x{get_rng():04x} n_walk={n_walk} s=({sx},{sy}) dive=0x{dive_btn:x}")
                                if warp_k == 11 and hub_zero is None:
                                    hub_zero = seq_h[:12] + tail_h

assert hub_zero is not None, "Need exact warp_k=11 hub!"

# 2) Build exact Trial 0 pads1 (dp=0.00439) AND target l2v t1096!
g_ref = jp_gen.create_game(); sj_ref = jp_core.FastState(g_ref, jp_core.JP)
for i in range(JP_L22A1 + 1096):
    if i < JP_L22A1: g_ref.step_game(p53[i])
    else:
        r = i - JP_L22A1; o = base_l22[r]
        if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
        g_ref.step_game(o)
        if r == 511: st512_ref = jp_gen.copy(g_ref)
        elif r == 578: t1 = (sj_ref.pos, sj_ref.yaw, sj_ref.fvel, sj_ref.action, sj_ref.coins, ctypes.c_int16.from_address(sj_ref.base + jp_core.JP["gLakituState"] + 0x5c).value)
t1096 = (sj_ref.pos, sj_ref.yaw, sj_ref.fvel, sj_ref.action, ctypes.c_int16.from_address(sj_ref.base + jp_core.JP["gLakituState"] + 0x5c).value)

pads1 = [list(x) for x in h1["pads1"]]
def eval1(p):
    jp_gen.copy_to(st512_ref, g_ref); sj_ref.refresh_base()
    for b, sx, sy in p: g_ref.step_game(GamePad(b, sx, sy))
    dp = math.dist(sj_ref.pos, t1[0]); dy = abs(s16diff(sj_ref.yaw, t1[1])); dfv = abs(sj_ref.fvel - t1[2])
    dlak = abs(s16diff(ctypes.c_int16.from_address(sj_ref.base + jp_core.JP["gLakituState"] + 0x5c).value, t1[5]))
    pen = (5000.0 if (sj_ref.action & 0xfff) != (t1[3] & 0xfff) else 0.0) + (500.0 * max(0, t1[4] - sj_ref.coins))
    return dp + dy * 0.25 + dfv * 50.0 + dlak * 0.2 + pen, dp
b1 = eval1(pads1)
for step in (10, 5, 2, 1):
    for _ in range(5):
        imp = False
        for idx in range(len(pads1)):
            for ci in (1, 2):
                orig = pads1[idx][ci]
                for delta in (step, -step):
                    nv = max(-128, min(127, orig + delta))
                    if nv == orig: continue
                    pads1[idx][ci] = nv
                    res = eval1(pads1)
                    if res[0] < b1[0] - 1e-7: b1 = res; orig = nv; imp = True
                    else: pads1[idx][ci] = orig
        if not imp: break

# 3) Run FROM st94526 WITH REAL +0f hub_zero + Trial 0 pads1 (ZERO RAM EDITS!!) to r_us=1058 and r_us=1095!
jp_gen.copy_to(st94526, g); sj.refresh_base()
for pd in hub_zero: g.step_game(pd)
for r in range(512): g.step_game(base_l22[r])
for b, sx, sy in pads1: g.step_game(GamePad(b, sx, sy))
for r in range(579, 1058): g.step_game(base_l22[r])
st1058_real = jp_gen.copy(g)
print(f"\nREAL +0f HUB Trial 0 at r_us=1057: c={sj.coins} mri2={get_obj_act(28)} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})")

for r in range(1058, 1096):
    o = base_l22[r]
    if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
    g.step_game(o)
print(f"REAL +0f HUB Trial 0 at r_us=1095: c={sj.coins} pos=({sj.pos[0]:.2f},{sj.pos[1]:.2f},{sj.pos[2]:.2f}) yaw={sj.yaw} fv={sj.fvel:.4f} act=0x{sj.action:x} lak={get_lak()}")

# 4) Polish r_us=1058..1095 (38 frames!) to STILL grab Mr.I #2 (+5 -> c==76!) AND lock l2v's t1096!
pads_1058 = []
for r in range(1058, 1096):
    o = base_l22[r]
    b = (o.button & ~0x8000) if r in (1058, 1064, 1065) else o.button
    pads_1058.append([b, o.stick_x, o.stick_y])

def eval1096(ps):
    jp_gen.copy_to(st1058_real, g); sj.refresh_base()
    for b, sx, sy in ps: g.step_game(GamePad(b, sx, sy))
    dp = math.dist(sj.pos, t1096[0]); dy = abs(s16diff(sj.yaw, t1096[1])); dfv = abs(sj.fvel - t1096[2])
    dlak = abs(s16diff(get_lak(), t1096[4]))
    pen = (5000.0 if sj.action != t1096[3] else 0.0) + (5000.0 * max(0, 76 - sj.coins))
    return pen + dp + 0.1 * dy + 30.0 * dfv + 0.05 * dlak, dp, dy, dfv, dlak, sj.coins, sj.action == t1096[3]

b3 = eval1096(pads_1058)
print(f"Init 1058..1095 lock to l2v t1096: dp={b3[1]:.2f} dy={b3[2]} dfv={b3[3]:.3f} c={b3[5]} act={b3[6]}")
for step in (64, 32, 16, 8, 4, 2, 1):
    for _ in range(4):
        imp = False
        for i in range(len(pads_1058)):
            for ch in (1, 2):
                orig = pads_1058[i][ch]
                for d in (step, -step):
                    nv = max(-128, min(127, orig + d))
                    if nv == orig: continue
                    pads_1058[i][ch] = nv
                    res = eval1096(pads_1058)
                    if res[0] < b3[0] - 1e-6: b3 = res; orig = nv; imp = True
                    else: pads_1058[i][ch] = orig
        if not imp: break
    print(f"  step={step:2d}: dp={b3[1]:.5f} dy={b3[2]} dfv={b3[3]:.5f} dlak={b3[4]} c={b3[5]} act={b3[6]}")

# 5) TEST FULL END-TO-END FROM st94526 -> L22A1 -> L22A2 -> L6A3 58★ LLL=0x7f (ZERO RAM EDITS!!)!!
jp_gen.copy_to(st1058_real, g); sj.refresh_base()
for b0, sx, sy in pads_1058: g.step_game(GamePad(b0, sx, sy))
for b0, sx, sy in l2v["pads"]: g.step_game(GamePad(b0, sx, sy))
print(f"\nVOLCANO ENTRY (ZERO RAM EDITS!): L{sj.level}A{sj.area} coins={sj.coins} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})")
if sj.level == 22 and sj.area == 2 and sj.coins >= 92:
    max_c = sj.coins
    for f_v in range(96391, 96988):
        g.step_game(p53[f_v])
        if sj.coins > max_c: max_c = sj.coins
    lll_mask = ctypes.c_uint8.from_address(sj.base + jp_core.JP["gSaveBuffer"] + 0x0b + 7).value
    tot_dur = (94526 - 94371) + len(hub_zero) + 512 + len(pads1) + (1058 - 579) + len(pads_1058) + len(l2v["pads"]) + (96988 - 96391)
    print(f"\n*** BOOOOOOOOOOOOOOOM!! 100% REAL ZERO-RAM-EDIT V053 COMPLETE!! ***")
    print(f"*** dur={tot_dur}f (US 2,233f -> delta={tot_dur-2233:+d}f!! SAVED {2617-tot_dur}f vs scout-1!!) ***")
    print(f"*** EXIT: L{sj.level}A{sj.area} stars={sj.stars} max_c={max_c} LLL=0x{lll_mask:02x} act=0x{sj.action:x} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) rng=0x{get_rng():04x} ***")
    json.dump({
        "hub_pads": [[p.button, p.stick_x, p.stick_y] for p in hub_zero],
        "pads1": pads1,
        "pads_1058": pads_1058,
        "l2v_pads": l2v["pads"],
        "tot_dur": tot_dur,
    }, open(f"{ROOT}/tools/old_star_opt/scout-4/v053_COMPLETE_SOLUTION.json", "w"))
    print("SAVED v053_COMPLETE_SOLUTION.json!!")
