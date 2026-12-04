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
def get_lak(s): return ctypes.c_int16.from_address(s.base + jp_core.JP["gLakituState"] + 0x5c).value

def dump_mri(s, r, label):
    ob = s.base + jp_core.JP["gObjectPool"] + 28 * 0x260
    act = ctypes.c_int32.from_address(ob + 0x14c).value
    tmr = ctypes.c_int32.from_address(ob + 0x154).value
    # oMrIUnkF4..0x110 (6 fields)
    f4 = [ctypes.c_int32.from_address(ob + off).value for off in (0xf4, 0xf8, 0xfc, 0x100, 0x104, 0x108, 0x10c, 0x110)]
    yaw = ctypes.c_int32.from_address(ob + 0xc8).value
    print(f"  [{label}] r={r:4d}: act={act} tmr={tmr:3d} yaw={yaw:6d} f4..110={f4} c={s.coins} rng=0x{get_rng(s):04x}")

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)

for i in range(JP_L22A1): g.step_game(p53[i])
for r in range(579):
    g.step_game(base_l22[r])
    if r == 511: st512 = jp_gen.copy(g)
    elif r == 578: t578 = (sj.pos, sj.yaw, sj.fvel, sj.action, sj.coins, get_lak(sj))

def build_p(steps, iters):
    p = [list(x) for x in h1["pads1"]]
    def eval1(pp):
        jp_gen.copy_to(st512, g); sj.refresh_base()
        for b, sx, sy in pp: g.step_game(GamePad(b, sx, sy))
        dp = math.dist(sj.pos, t578[0]); dy = abs(s16diff(sj.yaw, t578[1])); dfv = abs(sj.fvel - t578[2])
        dlak = abs(s16diff(get_lak(sj), t578[5]))
        pen = (5000.0 if (sj.action & 0xfff) != (t578[3] & 0xfff) else 0.0) + (500.0 * max(0, t578[4] - sj.coins))
        return dp + dy * 0.25 + dfv * 50.0 + dlak * 0.2 + pen, dp
    b1 = eval1(p)
    for step in steps:
        for _ in range(iters):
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
    return p

p_tight = build_p((10, 5, 2, 1), 5)
p_tr0 = build_p((8, 4, 2, 1), 3)

for label, pp in [("tr0 (WIN mri2=3)", p_tr0), ("tight (FAIL mri2=1)", p_tight)]:
    print(f"\n=== {label} ===")
    jp_gen.copy_to(st512, g); sj.refresh_base()
    for bb, sx, sy in pp: g.step_game(GamePad(bb, sx, sy))
    for r in range(579, 990):
        g.step_game(base_l22[r])
        if r in (915, 920, 930, 940, 950, 955, 960, 965, 970, 974, 978, 985):
            dump_mri(sj, r, label[:5])
