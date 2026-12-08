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

# Checkpoints at r=78, r=143 (flat running on stone floor y=154!)
for i in range(JP_L22A1 + 144):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
    r = i - JP_L22A1
    if r == 77: st78 = jp_gen.copy(g); rng78_0 = get_rng()
    elif r == 143:
        t143 = (sj.pos, sj.yaw, sj.fvel, sj.action, get_lak(), get_rng())

idx143_0 = seen[t143[5]]
print(f"Target JP[143]: act=0x{t143[3]:x} pos={tuple(round(v,2) for v in t143[0])} yaw={t143[1]} fv={t143[2]:.4f} rng=0x{t143[5]:04x}")

# Allowed dd143 values: ANY dd hitting off in (-10, -6, 3, -57, -64, -77) with -4 <= ew <= +4!
good_dd = {}
for toff in (-10, -6, 3, -57, -64, -77):
    for ew in range(-4, 5):
        dd = toff - 4 * ew
        if dd not in good_dd or ew < good_dd[dd][0]:
            good_dd[dd] = (ew, toff)
print(f"Allowed good_dd143 (ew in -4..+4): {sorted(good_dd.keys())}")

# Init pads r=78..143 (len 66) with the proven dstick=(-33,-23) on r=80..108!
pads = []
for r in range(78, 144):
    p = base_l22[r]
    if 80 <= r <= 108:
        pads.append([p.button, max(-127, min(127, p.stick_x - 33)), max(-127, min(127, p.stick_y - 23))])
    else:
        pads.append([p.button, p.stick_x, p.stick_y])

def eval143(ps):
    jp_gen.copy_to(st78, g); sj.refresh_base()
    for b, sx, sy in ps: g.step_game(GamePad(b, sx, sy))
    dp = math.dist(sj.pos, t143[0]); dy = abs(s16diff(sj.yaw, t143[1])); dfv = abs(sj.fvel - t143[2])
    dlak = abs(s16diff(get_lak(), t143[4]))
    dd = (seen[get_rng()] - idx143_0) % len(seq)
    if dd > 30000: dd -= len(seq)
    pen = 0.0
    if sj.action != t143[3]: pen += 5000.0
    if dd not in good_dd: pen += 50000.0
    return pen + dp + 0.05 * dy + 25.0 * dfv + 0.05 * dlak, dp, dy, dfv, dlak, dd, sj.action == t143[3]

best = eval143(pads)
print(f"Init JP[143]: dp={best[1]:.2f} dy={best[2]} dfv={best[3]:.3f} dd143={best[5]:+d} ok={best[5] in good_dd} act={best[6]}")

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
                    res = eval143(pads)
                    if res[0] < best[0] - 1e-6: best = res; orig = nv; imp = True
                    else: pads[i][ch] = orig
        if not imp: break
    print(f"  step={step:2d}: dp={best[1]:.5f} dy={best[2]} dfv={best[3]:.5f} dlak={best[4]} dd143={best[5]:+d} info={good_dd.get(best[5])} act={best[6]}")

# Verify FULL END-TO-END INTO L22A2 VOLCANO WITH 92 COINS!!
if best[5] in good_dd:
    ew, toff = good_dd[best[5]]
    jp_gen.copy_to(st78, g); sj.refresh_base()
    set_rng(seq[(seen[rng78_0] + 4 * ew) % len(seq)])
    for r in range(78, 1096):
        if r <= 143: o = GamePad(*pads[r - 78])
        else:
            o = base_l22[r]
            if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
        g.step_game(o)
        if r in (143, 189, 382, 642, 978, 1095):
            print(f"  FULL r={r:4d}: L{sj.level}A{sj.area} c={sj.coins:2d} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})")
    for b, sx, sy in l2v["pads"]: g.step_game(GamePad(b, sx, sy))
    print(f"  VOLCANO END (ew={ew:+d}f): L{sj.level}A{sj.area} coins={sj.coins} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})")
    if sj.level == 22 and sj.area == 2 and sj.coins >= 92:
        out_path = f"{ROOT}/tools/old_star_opt/scout-4/v053_link1_r78_143_FINAL.json"
        json.dump({"extra_walk": ew, "toff": toff, "dd143": best[5], "r_start": 78, "r_end": 143, "pads_78_143": pads, "dp143": best[1], "dy143": best[2], "dfv143": best[3]}, open(out_path, "w"))
        print(f"\n*** BOOOOOOM!! 100% END-TO-END 92-COIN L22A2 VOLCANO AT ew={ew:+d}f (TOTAL V053_DELTA={26+ew:+d}f!!) SAVED {out_path}!! ***")
