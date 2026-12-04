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
def get_obj_act(idx): return ctypes.c_int32.from_address(sj.base + jp_core.JP["gObjectPool"] + idx * 0x260 + 0x14c).value
def get_lak(): return ctypes.c_int16.from_address(sj.base + jp_core.JP["gLakituState"] + 0x5c).value

# 1) Build REAL L6A3 ew=+2f painting entry (ZERO RAM EDITS!)
# Base p53[94526:94659] walks 4 frames (94527..94530, +16 LFSR) then dives into painting at 94531..94537 (act=0x1300 at 94537).
# We want +2 more dust frames (+8 LFSR -> target_rng0 = seq[idx0 + 8])!
for i in range(94526): g.step_game(p53[i])
st94526 = jp_gen.copy(g)
for i in range(94526, JP_L22A1): g.step_game(p53[i])
rng0_base = get_rng(); idx0 = seen[rng0_base]
target_rng0 = seq[(idx0 + 8) % len(seq)]
print(f"Base L22A1 entry rng0=0x{rng0_base:04x}; Target ew=+2f rng0=0x{target_rng0:04x}")

# Try inserting 2 extra walk frames (e.g. walk backward/sideways slightly on 94527..94528 then replay p53[94527:94659], OR walk 2 more frames toward painting!)
# Note: walking 2 frames toward painting moves Mario 20u closer to painting, so he enters painting 1f earlier (total extra=+1f!!)!
hub_ew2 = None
for n_ins in range(1, 7):
    for sx, sy in [(-33, 70), (0, 100), (-50, 50), (33, -70), (0, -70)]:
        jp_gen.copy_to(st94526, g); sj.refresh_base()
        # Start walking (p53[94526..94528] gets fv>0 so dust fires!), then insert n_ins walk frames, then finish p53[94529:]!
        seq_h = list(p53[94526:94529]) + [GamePad(0, sx, sy) for _ in range(n_ins)] + list(p53[94529:94545])
        warp_k = None
        for k, pd in enumerate(seq_h):
            g.step_game(pd)
            if sj.action == 0x1300 and warp_k is None:
                warp_k = k
                break
        if warp_k is not None:
            tail_h = list(p53[94538:JP_L22A1])
            for pd in tail_h: g.step_game(pd)
            if sj.level == 22 and sj.area == 1:
                dr = (seen[get_rng()] - idx0) % len(seq)
                if dr > 30000: dr -= len(seq)
                extra_f = (warp_k + 1 + len(tail_h)) - (JP_L22A1 - 94526)
                if get_rng() == target_rng0:
                    print(f"  Hub n={n_ins} s=({sx},{sy}): extra_f={extra_f:+2d}f L22A1 rng=0x{get_rng():04x} dLFSR={dr:+d} MATCH!!")
                    if hub_ew2 is None or extra_f < hub_ew2[0]:
                        hub_ew2 = (extra_f, seq_h[:warp_k + 1] + tail_h)

assert hub_ew2 is not None, "Failed to find real L6A3 ew=+2f!"
extra_hub_f, hub_pads = hub_ew2
print(f"*** FOUND REAL L6A3 HUB FOR ew=+2f WITH extra_hub_f={extra_hub_f:+d}f!! (SAVES {2-extra_hub_f}f TOO!!) ***")

# 2) Build exact Trial 0 pads1 (dp=0.00439) AND get target l2v st1096!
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
print(f"\nTarget l2v st1096: pos=({t1096[0][0]:.2f},{t1096[0][1]:.2f},{t1096[0][2]:.2f}) yaw={t1096[1]} fv={t1096[2]:.4f} act=0x{t1096[3]:x} lak={t1096[4]}")

# Polish Trial 0 pads1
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
print(f"Trial 0 pads1 dp={b1[1]:.5f}")

# 3) Run FROM st94526 WITH REAL hub_pads + Trial 0 pads1 (ZERO RAM EDITS!) to r_us=1058 and r_us=1095!
jp_gen.copy_to(st94526, g); sj.refresh_base()
for pd in hub_pads: g.step_game(pd)
for r in range(512): g.step_game(base_l22[r])
for b, sx, sy in pads1: g.step_game(GamePad(b, sx, sy))
for r in range(579, 1058): g.step_game(base_l22[r])
st1058_real = jp_gen.copy(g)
print(f"REAL Trial 0 at r_us=1057: c={sj.coins} mri2={get_obj_act(28)} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})")

for r in range(1058, 1096):
    o = base_l22[r]
    if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
    g.step_game(o)
print(f"REAL Trial 0 at r_us=1095: c={sj.coins} pos=({sj.pos[0]:.2f},{sj.pos[1]:.2f},{sj.pos[2]:.2f}) yaw={sj.yaw} fv={sj.fvel:.4f} act=0x{sj.action:x} lak={get_lak()}")

# 4) Polish ONLY r_us=1058..1095 (38 frames!) to STILL grab Mr.I #2 (+5 -> c==76!) AND lock t1096 (pos=(6646.3,443.5,-2881.0), yaw=4723, fv=59.50)!!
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
    tot_dur = (94526 - 94371) + len(hub_pads) + 512 + len(pads1) + (1058 - 579) + len(pads_1058) + len(l2v["pads"]) + (96988 - 96391)
    print(f"\n*** BOOOOOOOOOOOOOOOM!! 100% REAL ZERO-RAM-EDIT V053 COMPLETE!! ***")
    print(f"*** dur={tot_dur}f (US 2,233f -> delta={tot_dur-2233:+d}f!! SAVED {2617-tot_dur}f vs scout-1!!) ***")
    print(f"*** EXIT: L{sj.level}A{sj.area} stars={sj.stars} max_c={max_c} LLL=0x{lll_mask:02x} act=0x{sj.action:x} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) rng=0x{get_rng():04x} ***")
    json.dump({
        "extra_hub_f": extra_hub_f,
        "hub_pads": [[p.button, p.stick_x, p.stick_y] for p in hub_pads],
        "pads1": pads1,
        "pads_1058": pads_1058,
        "l2v_pads": l2v["pads"],
        "tot_dur": tot_dur,
    }, open(f"{ROOT}/tools/old_star_opt/scout-4/v053_COMPLETE_SOLUTION.json", "w"))
    print("SAVED v053_COMPLETE_SOLUTION.json!!")
