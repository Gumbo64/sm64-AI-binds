import os, sys, math, ctypes, json, random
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

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)

for i in range(JP_L22A1): g.step_game(p53[i])
for r in range(579):
    g.step_game(base_l22[r])
    if r == 511: st512 = jp_gen.copy(g)
    elif r == 578: t578 = (sj.pos, sj.yaw, sj.fvel, sj.action, sj.coins, get_lak(sj))

# Build TIGHT pads1 (dp=0.00439 -> c642=37, c785=46!)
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

# Run HUB+0f TIGHT pads1 -> checkpoint st808 (c=47) and target t840 (c=54)!
jp_gen.copy_to(st512, g); sj.refresh_base()
for b0, sx, sy in p: g.step_game(GamePad(b0, sx, sy))
for r in range(579, 841):
    g.step_game(base_l22[r])
    if r == 807: st808 = jp_gen.copy(g)
    elif r == 840: t840 = (sj.pos, sj.yaw, sj.fvel, sj.action, sj.coins, get_lak(sj), get_rng(sj))
print(f"At r=840: c={t840[4]} act=0x{t840[3]:x} rng840=0x{t840[6]:04x} pos={tuple(round(v,2) for v in t840[0])}")

base_808 = [[base_l22[r].button, base_l22[r].stick_x, base_l22[r].stick_y] for r in range(808, 841)]
rng = random.Random(123)
seen_rng = {t840[6]}

def eval840(ps, avoid_rngs):
    jp_gen.copy_to(st808, g); sj.refresh_base()
    for bb, sx, sy in ps: g.step_game(GamePad(bb, sx, sy))
    dp = math.dist(sj.pos, t840[0]); dy = abs(s16diff(sj.yaw, t840[1])); dfv = abs(sj.fvel - t840[2])
    dlak = abs(s16diff(get_lak(sj), t840[5]))
    rg = get_rng(sj)
    pen = (5000.0 if sj.action != t840[3] else 0.0) + (2000.0 * max(0, t840[4] - sj.coins))
    if rg in avoid_rngs: pen += 500.0
    return pen + 5.0 * dp + 1.0 * dy + 50.0 * dfv + 0.2 * dlak, dp, dy, dfv, sj.coins, rg

for tr in range(25):
    ps = [list(x) for x in base_808]
    # Perturb 4..8 frames in early/mid r=808..832 to shift coin pickup order/frame!
    for _ in range(rng.randint(4, 10)):
        i = rng.randrange(0, 26)
        ps[i][1] = max(-128, min(127, ps[i][1] + rng.choice((-60, -40, -25, 25, 40, 60))))
        ps[i][2] = max(-128, min(127, ps[i][2] + rng.choice((-60, -40, -25, 25, 40, 60))))
    b = eval840(ps, seen_rng)
    for step in (32, 16, 8, 4, 2, 1):
        for _ in range(3):
            imp = False
            for i in range(len(ps)):
                for ch in (1, 2):
                    orig = ps[i][ch]
                    for d in (step, -step):
                        nv = max(-128, min(127, orig + d))
                        if nv == orig: continue
                        ps[i][ch] = nv
                        res = eval840(ps, seen_rng)
                        if res[0] < b[0] - 1e-7: b = res; orig = nv; imp = True
                        else: ps[i][ch] = orig
            if not imp: break
    dp, dy, dfv, c840, rg = b[1], b[2], b[3], b[4], b[5]
    if dp > 0.05 or c840 < 54 or rg in seen_rng:
        if tr < 5: print(f"  tr={tr:2d} skip: dp={dp:.4f} c={c840} rng=0x{rg:04x}", flush=True)
        continue
    seen_rng.add(rg)
    # Replay r=841..1095!
    jp_gen.copy_to(st808, g); sj.refresh_base()
    for bb, sx, sy in ps: g.step_game(GamePad(bb, sx, sy))
    m2 = -1
    for r in range(841, 1096):
        o = base_l22[r]
        if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
        g.step_game(o)
        if r == 978: m2 = get_obj_act(sj, 28)
    print(f"  tr={tr:2d} NEW rng840=0x{rg:04x} dp={dp:.5f} dy={dy} dfv={dfv:.5f} c840={c840} -> mri2={m2} c1095={sj.coins} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) yaw={sj.yaw}", flush=True)
    if m2 == 3 and sj.coins == 76:
        out = f"{ROOT}/tools/old_star_opt/scout-4/v053_REAL_HALF1_76c.json"
        json.dump({
            "extra_hub": 0, "pads1": p, "r808_end": 840, "pads_808": ps,
            "st1096": {"pos": list(sj.pos), "yaw": sj.yaw, "fv": sj.fvel, "act": sj.action, "lak": get_lak(sj), "coins": sj.coins},
        }, open(out, "w"))
        print(f"\n*** BOOOOOOOOOOOOOOOOOM!! 100% REAL ZERO-RAM-EDIT HUB+0f 76-COIN HALF 1!! SAVED {out}!! ***")
        sys.exit(0)
