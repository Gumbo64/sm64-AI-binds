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
JP_L22A1 = 94659; US_L22A1 = 66235

base_l22 = []
for r in range(1360):
    if 264 <= r <= 382: base_l22.append(GamePad(*lk["pads"][r - 264]))
    elif 685 <= r <= 708: base_l22.append(GamePad(*pab["pads_b"][r - 685]))
    else: base_l22.append(pus[US_L22A1 + r])

def s16diff(a, b):
    d = (a - b) & 0xffff
    return d - 65536 if d >= 32768 else d
def get_rng(s): return ctypes.c_uint16.from_address(s.base + jp_core.JP["gRandomSeed16"]).value
def get_obj_act(s, idx): return ctypes.c_int32.from_address(s.base + jp_core.JP["gObjectPool"] + idx * 0x260 + 0x14c).value
def get_lak(s): return ctypes.c_int16.from_address(s.base + jp_core.JP["gLakituState"] + 0x5c).value

def lfsr_step(r):
    if r == 0x560a: r = 0
    s0 = (r & 0xff) << 8; s0 = s0 ^ r
    r = ((s0 & 0xff) << 8) | ((s0 & 0xff00) >> 8)
    s0 = ((s0 & 0xff) << 1) ^ r
    s1 = (s0 >> 1) ^ 0xff80
    if (s0 & 1) == 0: r = 0 if s1 == 0xaa55 else (s1 ^ 0x1ff4)
    else: r = s1 ^ 0x8180
    return r & 0xffff

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)

for i in range(JP_L22A1): g.step_game(p53[i])
ref_pos = {}
prev_act = None
for r in range(579):
    g.step_game(base_l22[r])
    if r == 136: st137 = jp_gen.copy(g)
    if 145 <= r <= 200:
        ref_pos[r] = (sj.pos, sj.yaw, sj.fvel, sj.action, get_lak(sj), get_rng(sj))
        if sj.action != prev_act:
            print(f"  ref r={r:3d}: act=0x{sj.action:08x} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.1f} rng=0x{get_rng(sj):04x}")
            prev_act = sj.action
    if r == 511: st512 = jp_gen.copy(g)
    elif r == 578: t578 = (sj.pos, sj.yaw, sj.fvel, sj.action, sj.coins, get_lak(sj))

t200 = ref_pos[200]
rng200_win8 = t200[5]
for _ in range(8): rng200_win8 = lfsr_step(rng200_win8)
rng145_win8 = ref_pos[145][5]
for _ in range(8): rng145_win8 = lfsr_step(rng145_win8)

# Build TIGHT pads1 (dp=0.00439)
p = [list(x) for x in h1["pads1"]]
def eval1(pp):
    jp_gen.copy_to(st512, g); sj.refresh_base()
    for b, sx, sy in pp: g.step_game(GamePad(b, sx, sy))
    dp = math.dist(sj.pos, t578[0]); dy = abs(s16diff(sj.yaw, t578[1])); dfv = abs(sj.fvel - t578[2])
    dlak = abs(s16diff(get_lak(sj), t578[5]))
    pen = (5000.0 if (sj.action & 0xfff) != (t578[3] & 0xfff) else 0.0) + (500.0 * max(0, t578[4] - sj.coins))
    return dp + dy * 0.25 + dfv * 50.0 + dlak * 0.2 + pen, dp
b1 = eval1(p)
for step in (10, 5, 2, 1):
    for _ in range(5):
        imp = False
        for idx in range(len(p)):
            for ci in (1, 2):
                orig = p[idx][ci]
                for delta in (step, -step):
                    nv = max(-128, min(127, orig + delta))
                    if nv == orig: continue
                    p[idx][ci] = nv
                    res = eval1(p)
                    if res[0] < b1[0] - 1e-7: b1 = res; orig = nv; imp = True
                    else: p[idx][ci] = orig
        if not imp: break

# Step 1: Polish r=137..175 with 142=0,143=0 (fixed or penalized for rng145==rng145_win8) to track ref_pos[155,165,175] -> hit shell box!
ps_opt = [[base_l22[r].button, base_l22[r].stick_x, base_l22[r].stick_y] for r in range(137, 201)]
ps_opt[142 - 137] = [0, 0, 0]
ps_opt[143 - 137] = [0, 0, 0]

def eval_track(ps, phase=1):
    jp_gen.copy_to(st137, g); sj.refresh_base()
    tr_err = 0.0; r145_ok = False
    for idx, (bb, sx, sy) in enumerate(ps):
        g.step_game(GamePad(bb, sx, sy))
        r = 137 + idx
        if r == 145: r145_ok = (get_rng(sj) == rng145_win8)
        if phase == 1 and r in (152, 160, 168, 175, 185):
            tr_err += math.dist(sj.pos, ref_pos[r][0])
            if sj.action != ref_pos[r][3]: tr_err += 1500.0
    dp = math.dist(sj.pos, t200[0]); dy = abs(s16diff(sj.yaw, t200[1])); dfv = abs(sj.fvel - t200[2])
    dlak = abs(s16diff(get_lak(sj), t200[4]))
    rg_ok = (get_rng(sj) == rng200_win8)
    pen = (0.0 if r145_ok else 20000.0) + (0.0 if sj.action == t200[3] else 5000.0)
    if phase == 2 and not rg_ok: pen += 5000.0
    return pen + tr_err + 5.0 * dp + 0.5 * dy + 50.0 * dfv + 0.2 * dlak, dp, dy, dfv, rg_ok, sj.action == t200[3], r145_ok

# Phase 1: Track intermediate frames so Mario hits shell box cleanly while keeping rng145==rng145_win8!
b = eval_track(ps_opt, 1)
print(f"\nPhase 1 init: dp200={b[1]:.2f} act200={b[5]} rng200={b[4]} rng145={b[6]}")
for step in (64, 32, 16, 8, 4):
    for _ in range(3):
        imp = False
        for i in range(len(ps_opt)):
            for ch in (1, 2):
                orig = ps_opt[i][ch]
                for d in (step, -step):
                    nv = max(-128, min(127, orig + d))
                    if nv == orig: continue
                    ps_opt[i][ch] = nv
                    res = eval_track(ps_opt, 1)
                    if res[0] < b[0] - 1e-6: b = res; orig = nv; imp = True
                    else: ps_opt[i][ch] = orig
        if not imp: break
    print(f"  P1 step={step:2d}: dp200={b[1]:.4f} dy={b[2]} dfv={b[3]:.4f} act200={b[5]} rng200={b[4]} rng145={b[6]}", flush=True)

# Phase 2: Fine polish directly onto t200 + exact rng200_win8!
b = eval_track(ps_opt, 2)
for step in (16, 8, 4, 2, 1):
    for _ in range(4):
        imp = False
        for i in range(len(ps_opt)):
            for ch in (1, 2):
                orig = ps_opt[i][ch]
                for d in (step, -step):
                    nv = max(-128, min(127, orig + d))
                    if nv == orig: continue
                    ps_opt[i][ch] = nv
                    res = eval_track(ps_opt, 2)
                    if res[0] < b[0] - 1e-7: b = res; orig = nv; imp = True
                    else: ps_opt[i][ch] = orig
        if not imp: break
    print(f"  P2 step={step:2d}: dp200={b[1]:.5f} dy={b[2]} dfv={b[3]:.5f} act200={b[5]} rng200={b[4]}", flush=True)

# FULL ZERO-RAM-EDIT VERIFICATION ON HUB+0f!!
jp_gen.copy_to(st137, g); sj.refresh_base()
for bb, sx, sy in ps_opt: g.step_game(GamePad(bb, sx, sy))
for r in range(201, 512): g.step_game(base_l22[r])
for bb, sx, sy in p: g.step_game(GamePad(bb, sx, sy))
c642 = c785 = m2 = 0
for r in range(579, 1096):
    o = base_l22[r]
    if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
    g.step_game(o)
    if r == 642: c642 = sj.coins
    elif r == 785: c785 = sj.coins
    elif r == 978: m2 = get_obj_act(sj, 28)
print(f"\nFULL CHECK HUB+0f (ZERO HUB CHANGES, ZERO EXTRA FRAMES!!): c642={c642} c785={c785} mri2={m2} c1095={sj.coins} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) yaw={sj.yaw} fv={sj.fvel:.2f} act=0x{sj.action:x}")
if c642 == 37 and c785 == 46 and m2 == 3 and sj.coins == 76:
    out = f"{ROOT}/tools/old_star_opt/scout-4/v053_REAL_HALF1_76c.json"
    json.dump({
        "extra_hub": 0, "r137_end": 200, "pads_137": ps_opt, "pads1": p,
        "st1096": {"pos": list(sj.pos), "yaw": sj.yaw, "fv": sj.fvel, "act": sj.action, "lak": get_lak(sj), "coins": sj.coins},
    }, open(out, "w"))
    print(f"*** BOOOOOOOOOOOOOOOM!! 100% REAL ZERO-RAM-EDIT HUB+0f 76-COIN HALF 1!! SAVED {out}!! ***")
