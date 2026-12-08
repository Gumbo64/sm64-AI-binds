import os, sys, math, ctypes, json
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p53 = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-1/v053_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)
lk = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_lock_r382_mri1_red2.json"))
pab = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_patch_a2b.json"))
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
def set_rng(v): ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = v
def get_lak(): return ctypes.c_int16.from_address(sj.base + jp_core.JP["gLakituState"] + 0x5c).value

# Checkpoints at r=62 (on stone floor BEFORE dive!) and r=143 (flat running on stone floor y=154!)
for i in range(JP_L22A1 + 144):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
    r = i - JP_L22A1
    if r == 61: st62 = jp_gen.copy(g); rng62_0 = get_rng()
    elif r == 77: st78 = jp_gen.copy(g); rng78_0 = get_rng()
    elif r == 126: t126 = (sj.pos, sj.yaw, sj.fvel, sj.action, get_lak(), get_rng())
    elif r == 143: t143 = (sj.pos, sj.yaw, sj.fvel, sj.action, get_lak(), get_rng())

idx126_0 = seen[t126[5]]
idx143_0 = seen[t143[5]]

good_dd = {}
for toff in (-10, -6, 3, -57, -64, -77):
    for ew in range(-4, 5):
        dd = toff - 4 * ew
        if dd not in good_dd or ew < good_dd[dd][0]:
            good_dd[dd] = (ew, toff)

# Init r=78..126 with dstick=(-33,-23) ONLY on r=80..93 (just enough to trigger r=92 dd=-1!), then base on 94..126!
pads = []
for r in range(78, 127):
    p = base_l22[r]
    if 80 <= r <= 93:
        pads.append([p.button, max(-127, min(127, p.stick_x - 33)), max(-127, min(127, p.stick_y - 23))])
    else:
        pads.append([p.button, p.stick_x, p.stick_y])

def eval126(ps):
    jp_gen.copy_to(st78, g); sj.refresh_base()
    for b, sx, sy in ps: g.step_game(GamePad(b, sx, sy))
    dp = math.dist(sj.pos, t126[0]); dy = abs(s16diff(sj.yaw, t126[1])); dfv = abs(sj.fvel - t126[2])
    dlak = abs(s16diff(get_lak(), t126[4]))
    dd = (seen[get_rng()] - idx126_0) % len(seq)
    if dd > 30000: dd -= len(seq)
    pen = (5000.0 if sj.action != t126[3] else 0.0) + (50000.0 if dd not in good_dd else 0.0)
    return pen + dp + 0.05 * dy + 25.0 * dfv + 0.05 * dlak, dp, dy, dfv, dlak, dd, sj.action == t126[3]

b = eval126(pads)
print(f"Init r=78..126 (80..93 shift): dp126={b[1]:.2f} dy={b[2]} dfv={b[3]:.3f} dd126={b[5]:+d} ok={b[5] in good_dd} act={b[6]}")

# Also check if shifting ONLY r=80..92 or r=78..92 triggers dd126=-1 with even smaller dp126!
for r_hi in (92, 93, 94, 95):
    for sx_d in (-40, -33, -25, -20, -15):
        for sy_d in (-30, -23, -15, 0, 15, 30):
            ps = []
            for r in range(78, 127):
                p = base_l22[r]
                if 78 <= r <= r_hi:
                    ps.append([p.button, max(-127, min(127, p.stick_x + sx_d)), max(-127, min(127, p.stick_y + sy_d))])
                else:
                    ps.append([p.button, p.stick_x, p.stick_y])
            res = eval126(ps)
            if res[5] in good_dd and res[6] and res[0] < b[0]:
                b = res; pads = ps
print(f"Best grid init JP[126]: dp126={b[1]:.2f} dy={b[2]} dfv={b[3]:.3f} dd126={b[5]:+d} info={good_dd.get(b[5])} act={b[6]}")

for step in (64, 32, 16, 8, 4, 2, 1):
    for _ in range(4):
        imp = False
        for i in range(len(pads)):
            for ch in (1, 2):
                orig = pads[i][ch]
                for d in (step, -step):
                    nv = max(-127, min(127, orig + d))
                    if nv == orig: continue
                    pads[i][ch] = nv
                    res = eval126(pads)
                    if res[0] < b[0] - 1e-6: b = res; orig = nv; imp = True
                    else: pads[i][ch] = orig
        if not imp: break
    print(f"  step={step:2d}: dp126={b[1]:.5f} dy={b[2]} dfv={b[3]:.5f} dlak={b[4]} dd126={b[5]:+d} info={good_dd.get(b[5])} act={b[6]}")

# If dp126 > 0.05, also extend polish through r=127..143 (flat stone floor!)
pads_full = pads + [[base_l22[r].button, base_l22[r].stick_x, base_l22[r].stick_y] for r in range(127, 144)]
def eval143(ps):
    jp_gen.copy_to(st78, g); sj.refresh_base()
    for b0, sx, sy in ps: g.step_game(GamePad(b0, sx, sy))
    dp = math.dist(sj.pos, t143[0]); dy = abs(s16diff(sj.yaw, t143[1])); dfv = abs(sj.fvel - t143[2])
    dlak = abs(s16diff(get_lak(), t143[4]))
    dd = (seen[get_rng()] - idx143_0) % len(seq)
    if dd > 30000: dd -= len(seq)
    pen = (5000.0 if sj.action != t143[3] else 0.0) + (50000.0 if dd not in good_dd else 0.0)
    return pen + dp + 0.05 * dy + 25.0 * dfv + 0.05 * dlak, dp, dy, dfv, dlak, dd, sj.action == t143[3]

b2 = eval143(pads_full)
print(f"\nExtend to JP[143] init: dp143={b2[1]:.3f} dy={b2[2]} dfv={b2[3]:.4f} dd143={b2[5]:+d} ok={b2[5] in good_dd} act={b2[6]}")
for step in (32, 16, 8, 4, 2, 1):
    for _ in range(3):
        imp = False
        for i in range(len(pads_full)):
            for ch in (1, 2):
                orig = pads_full[i][ch]
                for d in (step, -step):
                    nv = max(-127, min(127, orig + d))
                    if nv == orig: continue
                    pads_full[i][ch] = nv
                    res = eval143(pads_full)
                    if res[0] < b2[0] - 1e-6: b2 = res; orig = nv; imp = True
                    else: pads_full[i][ch] = orig
        if not imp: break
    print(f"  143 step={step:2d}: dp143={b2[1]:.5f} dy={b2[2]} dfv={b2[3]:.5f} dlak={b2[4]} dd143={b2[5]:+d} info={good_dd.get(b2[5])} act={b2[6]}")

if b2[5] in good_dd:
    ew, toff = good_dd[b2[5]]
    jp_gen.copy_to(st78, g); sj.refresh_base()
    set_rng(seq[(seen[rng78_0] + 4 * ew) % len(seq)])
    for r in range(78, 1096):
        if r <= 143: o = GamePad(*pads_full[r - 78])
        else:
            o = base_l22[r]
            if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
        g.step_game(o)
        if r in (143, 189, 382, 642, 978, 1095):
            print(f"  FULL r={r:4d}: L{sj.level}A{sj.area} c={sj.coins:2d} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})")
    for b0, sx, sy in l2v["pads"]: g.step_game(GamePad(b0, sx, sy))
    print(f"  *** VOLCANO END (ew={ew:+d}f): L{sj.level}A{sj.area} coins={sj.coins} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) ***")
    if sj.level == 22 and sj.area == 2 and sj.coins >= 92:
        out_path = f"{ROOT}/tools/old_star_opt/scout-4/v053_link1_r78_143_FINAL.json"
        json.dump({"extra_walk": ew, "toff": toff, "dd143": b2[5], "r_start": 78, "r_end": 143, "pads_78_143": pads_full, "dp143": b2[1], "dy143": b2[2], "dfv143": b2[3]}, open(out_path, "w"))
        print(f"\n*** BOOOOOOM!! 100% END-TO-END 92-COIN L22A2 VOLCANO AT ew={ew:+d}f (TOTAL V053_DELTA={26+ew:+d}f!!) SAVED {out_path}!! ***")
