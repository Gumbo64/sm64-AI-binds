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
def get_gt(s): return ctypes.c_uint32.from_address(s.base + jp_core.JP["gGlobalTimer"]).value
def get_obj_act(s, idx): return ctypes.c_int32.from_address(s.base + jp_core.JP["gObjectPool"] + idx * 0x260 + 0x14c).value
def get_lak(s): return ctypes.c_int16.from_address(s.base + jp_core.JP["gLakituState"] + 0x5c).value

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)

# 1) Inspect p53[94490:94545] to see exact L6A3 hub actions & dust frames!
for i in range(94490): g.step_game(p53[i])
st94490 = jp_gen.copy(g)
print("p53 L6A3 frames 94490..94542:")
prev_r = get_rng(sj)
for i in range(94490, 94542):
    g.step_game(p53[i])
    r = get_rng(sj)
    if r != prev_r or i >= 94520:
        print(f"  f={i}: pad=({p53[i].button:#x},{p53[i].stick_x:4d},{p53[i].stick_y:4d}) act=0x{sj.action:x} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) rng=0x{r:04x}{' *RNG*' if r!=prev_r else ''}")
    prev_r = r

# Build TIGHT pads1 (dp=0.00439)
jp_gen.copy_to(st94490, g); sj.refresh_base()
for i in range(94490, JP_L22A1): g.step_game(p53[i])
st_l22_base = jp_gen.copy(g)
for r in range(579):
    g.step_game(base_l22[r])
    if r == 511: st512 = jp_gen.copy(g)
    elif r == 578: t578 = (sj.pos, sj.yaw, sj.fvel, sj.action, sj.coins, get_lak(sj))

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

# 2) Test ZERO-EXTRA-FRAME (+0f, gt=94660!) L6A3 hub RNG manipulation during 94515..94538!
# Remember: Mario can press B (punch/kick), Z (crouch), A (jump), or turn/skid on 94524..94536 and STILL hit LLL painting on EXACT frame 94537 (extra_hub = 0f, gt = 94660!)!
jp_gen.copy_to(st94490, g); sj.refresh_base()
for i in range(94490, 94520): g.step_game(p53[i])
st94520 = jp_gen.copy(g)

seen_rng0 = {0xf4c4}
def test_hub_cand(hub_94520_to_end, desc):
    jp_gen.copy_to(st94520, g); sj.refresh_base()
    for pd in hub_94520_to_end: g.step_game(pd)
    if not (sj.level == 22 and sj.area == 1): return False
    ex_h = len(hub_94520_to_end) - (JP_L22A1 - 94520)
    r0 = get_rng(sj); gt0 = get_gt(sj)
    if ex_h == 0 and r0 in seen_rng0: return False
    if ex_h == 0: seen_rng0.add(r0)
    # Run base_l22[0:512] + p + base_l22[579:1096] (with known_adrop)!
    if ex_h == 0:
        for r in range(512): g.step_game(base_l22[r])
        for b0, sx, sy in p: g.step_game(GamePad(b0, sx, sy))
        c642 = c785 = m2 = 0
        for r in range(579, 1096):
            o = base_l22[r]
            if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
            g.step_game(o)
            if r == 642: c642 = sj.coins
            elif r == 785: c785 = sj.coins
            elif r == 978: m2 = get_obj_act(sj, 28)
        print(f"  [HUB+0f] {desc:28s}: rng0=0x{r0:04x} c642={c642} c785={c785} mri2={m2} c1095={sj.coins}", flush=True)
        if c642 == 37 and c785 == 46 and m2 == 3 and sj.coins == 76:
            out = f"{ROOT}/tools/old_star_opt/scout-4/v053_REAL_HALF1_76c.json"
            json.dump({
                "extra_hub": 0, "hub_start": 94520,
                "hub_pads": [[pd.button, pd.stick_x, pd.stick_y] for pd in hub_94520_to_end],
                "pads1": p,
                "st1096": {"pos": list(sj.pos), "yaw": sj.yaw, "fv": sj.fvel, "act": sj.action, "lak": get_lak(sj), "coins": sj.coins},
            }, open(out, "w"))
            print(f"\n*** BOOOOOOOOOOOOM!! ZERO-EXTRA-FRAME HUB+0f 76-COIN REAL HALF 1!! SAVED {out}!! ***")
            return True
    return False

print("\nTesting +0f L6A3 hub RNG manipulations (gt=94660 UNCHANGED!!):")
# Scan stick/button tweaks on 94525..94537 that still hit act==0x1300 on EXACT frame 94537!
base_h = list(p53[94520:JP_L22A1])
for f_mod in range(94524, 94538):
    idx = f_mod - 94520
    o = base_h[idx]
    for b_add in (0, 0x2000, 0x4000, 0x8000):
        for sx, sy in ((o.stick_x, o.stick_y), (0, 0), (-127, 0), (127, 0), (0, -127), (0, 127), (-64, 64), (64, 64)):
            cand = list(base_h)
            cand[idx] = GamePad(o.button ^ b_add, sx, sy)
            if test_hub_cand(cand, f"f={f_mod} b^{b_add:#x} ({sx},{sy})"):
                sys.exit(0)

# Also scan 2-frame neutral/walk changes on 94526..94535!
for f1 in range(94526, 94535):
    for f2 in range(f1 + 1, 94537):
        cand = list(base_h)
        cand[f1 - 94520] = GamePad(0, 0, 0)
        cand[f2 - 94520] = GamePad(0, 0, 0)
        if test_hub_cand(cand, f"zero f={f1},{f2}"):
            sys.exit(0)
print("Done +0f scan.")
