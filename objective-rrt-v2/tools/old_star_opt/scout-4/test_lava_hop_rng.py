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

jp_gen.copy_to(st512, g); sj.refresh_base()
for b0, sx, sy in p: g.step_game(GamePad(b0, sx, sy))
for r in range(579, 955):
    g.step_game(base_l22[r])
    if r == 807: st808 = jp_gen.copy(g)
    elif r == 914: st915 = jp_gen.copy(g)
    elif r == 945: t945 = (sj.pos, sj.yaw, sj.fvel, sj.action, sj.coins, get_lak(sj), get_rng(sj))
print(f"Base r=945: c={t945[4]} act=0x{t945[3]:x} rng945=0x{t945[6]:04x} pos={tuple(round(v,1) for v in t945[0])}")

# 1) Test delaying jump on lava at r=916 by d=1..6 frames (stay on lava extra frames -> lava smoke/splash RNG!)
print("\nTesting lava jump delay at r=916 (d=1..6 frames on lava -> RNG shift!):")
for d_l in range(1, 7):
    jp_gen.copy_to(st915, g); sj.refresh_base()
    for r in range(915, 1096):
        o = base_l22[r]
        if 916 <= r < 916 + d_l: o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
        elif r == 916 + d_l: o = GamePad(o.button | 0x8000, o.stick_x, o.stick_y)
        if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
        g.step_game(o)
        if r == 945: r945 = get_rng(sj); dp945 = math.dist(sj.pos, t945[0]); c945 = sj.coins
        elif r == 978: m2 = get_obj_act(sj, 28)
    print(f"  lava_delay={d_l}f: rng945=0x{r945:04x} (diff={r945!=t945[6]}) dp945={dp945:5.1f} c945={c945} -> mri2={m2} c1095={sj.coins} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) yaw={sj.yaw}")

# 2) Test tiny shell hop on flat y=307 platform at r=809..825!
print("\nTesting shell hop (A for 1f) on y=307 at r=809..824:")
for r_hop in range(809, 825):
    jp_gen.copy_to(st808, g); sj.refresh_base()
    for r in range(808, 946):
        o = base_l22[r]
        if r == r_hop: o = GamePad(o.button | 0x8000, o.stick_x, o.stick_y)
        elif r == r_hop - 1: o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
        g.step_game(o)
        if r == 840: c840 = sj.coins; r840 = get_rng(sj)
    print(f"  hop r={r_hop}: c840={c840} rng840=0x{r840:04x} rng945=0x{get_rng(sj):04x} (diff={get_rng(sj)!=t945[6]}) dp945={math.dist(sj.pos,t945[0]):5.1f}")
