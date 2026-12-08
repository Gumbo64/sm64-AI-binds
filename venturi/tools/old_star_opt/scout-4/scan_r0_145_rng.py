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

def lfsr_dist(a, b, maxd=500):
    x = a
    for k in range(maxd + 1):
        if x == b: return k
        x = lfsr_step(x)
    x = b
    for k in range(1, maxd + 1):
        if x == a: return -k
        x = lfsr_step(x)
    return None

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)

for i in range(JP_L22A1): g.step_game(p53[i])
st0 = jp_gen.copy(g)
prev_act = None; prev_r = get_rng(sj)
print("L22A1 r=0..160 actions:")
for r in range(160):
    g.step_game(base_l22[r])
    rg = get_rng(sj)
    if sj.action != prev_act:
        print(f"  r={r:3d}: act=0x{sj.action:08x} btn=0x{base_l22[r].button:04x} s=({base_l22[r].stick_x:4d},{base_l22[r].stick_y:4d}) pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) rng=0x{rg:04x}")
        prev_act = sj.action
    if r == 145: t145 = (sj.pos, sj.yaw, sj.fvel, sj.action, get_lak(sj), rg)
    prev_r = rg

# Also check WHICH LFSR offsets +k at r=145 (on HUB+0f, gt=94660, TIGHT pads1!) win c642=37 & c785=46 & mri2=3 & c1095=76!
jp_gen.copy_to(st0, g); sj.refresh_base()
for r in range(579):
    g.step_game(base_l22[r])
    if r == 145: st146 = jp_gen.copy(g)
    elif r == 511: st512 = jp_gen.copy(g)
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

# Check winning offsets at r=145!
wins145 = []
cur = t145[5]
for k in range(1, 35):
    cur = lfsr_step(cur)
    jp_gen.copy_to(st146, g); sj.refresh_base()
    ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = cur
    for r in range(146, 512): g.step_game(base_l22[r])
    for b0, sx, sy in p: g.step_game(GamePad(b0, sx, sy))
    c642 = c785 = m2 = 0
    for r in range(579, 1096):
        o = base_l22[r]
        if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
        g.step_game(o)
        if r == 642: c642 = sj.coins
        elif r == 785: c785 = sj.coins
        elif r == 978: m2 = get_obj_act(sj, 28)
    if c642 == 37 and c785 == 46 and m2 == 3 and sj.coins == 76:
        wins145.append(k)
print(f"Winning +k LFSR offsets at r=145 (c642=37, c785=46, mri2=3, c1095=76): {wins145}")

# ALSO check if ANY 1-frame tweak in r=0..145 shifts rng145 WITHOUT breaking anything!
print("\nScanning 1-frame tweaks in r=0..145 for RNG shifts at r=145:")
hits = 0
for r_t in range(0, 145):
    o0 = base_l22[r_t]
    for pad_t in (GamePad(o0.button ^ 0x8000, o0.stick_x, o0.stick_y), GamePad(o0.button ^ 0x4000, o0.stick_x, o0.stick_y), GamePad(o0.button ^ 0x2000, o0.stick_x, o0.stick_y), GamePad(o0.button, 0, 0)):
        jp_gen.copy_to(st0, g); sj.refresh_base()
        for r in range(146):
            g.step_game(pad_t if r == r_t else base_l22[r])
        rg = get_rng(sj); dp = math.dist(sj.pos, t145[0])
        if rg != t145[5] and dp < 80.0:
            dl = lfsr_dist(t145[5], rg, 200)
            print(f"  r_t={r_t:3d} pad=({pad_t.button:#x},{pad_t.stick_x:4d},{pad_t.stick_y:4d}): dp145={dp:5.2f} act_ok={sj.action==t145[3]} dLFSR={dl} {'<-- WIN!' if dl in wins145 else ''}")
            hits += 1
            if hits >= 25: break
    if hits >= 25: break
