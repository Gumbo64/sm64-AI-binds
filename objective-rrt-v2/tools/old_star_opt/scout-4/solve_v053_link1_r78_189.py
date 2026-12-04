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

# Checkpoints at r=78, r=110, r=126, r=143, r=189
for i in range(JP_L22A1 + 190):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
    r = i - JP_L22A1
    if r == 77: st78 = jp_gen.copy(g); rng78_0 = get_rng()
    elif r == 110: t110 = (sj.pos, sj.yaw, sj.fvel, sj.action, get_lak(), get_rng())
    elif r == 126: t126 = (sj.pos, sj.yaw, sj.fvel, sj.action, get_lak(), get_rng())
    elif r == 143: t143 = (sj.pos, sj.yaw, sj.fvel, sj.action, get_lak(), get_rng())
    elif r == 189: t189 = (sj.pos, sj.yaw, sj.fvel, sj.action, get_lak(), get_rng())

idx110_0 = seen[t110[5]]; idx189_0 = seen[t189[5]]

good_dd = {}
for toff in (-10, -6, 3, -57, -64, -77):
    for ew in range(-4, 5):
        dd = toff - 4 * ew
        if dd not in good_dd or ew < good_dd[dd][0]:
            good_dd[dd] = (ew, toff)

# Phase 1: Polish r=78..110 (33 frames!) starting from dstick=(-33,-23) on 80..108, KEEPING dd110 in good_dd!
pads1 = []
for r in range(78, 111):
    p = base_l22[r]
    if 80 <= r <= 108:
        pads1.append([p.button, max(-127, min(127, p.stick_x - 33)), max(-127, min(127, p.stick_y - 23))])
    else:
        pads1.append([p.button, p.stick_x, p.stick_y])

def eval110(ps):
    jp_gen.copy_to(st78, g); sj.refresh_base()
    for b, sx, sy in ps: g.step_game(GamePad(b, sx, sy))
    dp = math.dist(sj.pos, t110[0]); dy = abs(s16diff(sj.yaw, t110[1])); dfv = abs(sj.fvel - t110[2])
    dd = (seen[get_rng()] - idx110_0) % len(seq)
    if dd > 30000: dd -= len(seq)
    pen = (5000.0 if sj.action != t110[3] else 0.0) + (50000.0 if dd not in good_dd else 0.0)
    return pen + dp + 0.05 * dy + 20.0 * dfv, dp, dy, dfv, dd, sj.action == t110[3]

b1 = eval110(pads1)
print(f"Phase 1 init JP[110]: dp={b1[1]:.2f} dy={b1[2]} dfv={b1[3]:.3f} dd110={b1[4]:+d} act={b1[5]}")
for step in (64, 32, 16, 8, 4, 2, 1):
    for _ in range(4):
        imp = False
        for i in range(len(pads1)):
            for ch in (1, 2):
                orig = pads1[i][ch]
                for d in (step, -step):
                    nv = max(-127, min(127, orig + d))
                    if nv == orig: continue
                    pads1[i][ch] = nv
                    res = eval110(pads1)
                    if res[0] < b1[0] - 1e-6: b1 = res; orig = nv; imp = True
                    else: pads1[i][ch] = orig
        if not imp: break
    print(f"  P1 step={step:2d}: dp={b1[1]:.5f} dy={b1[2]} dfv={b1[3]:.5f} dd110={b1[4]:+d} act={b1[5]}")

# Phase 2: Append r=111..189 (79 frames, on foot -> Koopa Shell!) and polish r=111..189 to lock JP[189] to dp=0.0001u!
jp_gen.copy_to(st78, g); sj.refresh_base()
for b, sx, sy in pads1: g.step_game(GamePad(b, sx, sy))
st111 = jp_gen.copy(g)
pads2 = [[base_l22[r].button, base_l22[r].stick_x, base_l22[r].stick_y] for r in range(111, 190)]

def eval189(ps):
    jp_gen.copy_to(st111, g); sj.refresh_base()
    for b, sx, sy in ps: g.step_game(GamePad(b, sx, sy))
    dp = math.dist(sj.pos, t189[0]); dy = abs(s16diff(sj.yaw, t189[1])); dfv = abs(sj.fvel - t189[2])
    dlak = abs(s16diff(get_lak(), t189[4]))
    dd = (seen[get_rng()] - idx189_0) % len(seq)
    if dd > 30000: dd -= len(seq)
    pen = (5000.0 if sj.action != t189[3] else 0.0) + (50000.0 if dd not in good_dd else 0.0)
    return pen + dp + 0.1 * dy + 30.0 * dfv + 0.05 * dlak, dp, dy, dfv, dlak, dd, sj.action == t189[3]

b2 = eval189(pads2)
print(f"\nPhase 2 init JP[189]: dp={b2[1]:.2f} dy={b2[2]} dfv={b2[3]:.3f} dd189={b2[5]:+d} ok={b2[5] in good_dd} act={b2[6]}")
for step in (64, 32, 16, 8, 4, 2, 1):
    for _ in range(4):
        imp = False
        for i in range(len(pads2)):
            for ch in (1, 2):
                orig = pads2[i][ch]
                for d in (step, -step):
                    nv = max(-127, min(127, orig + d))
                    if nv == orig: continue
                    pads2[i][ch] = nv
                    res = eval189(pads2)
                    if res[0] < b2[0] - 1e-6: b2 = res; orig = nv; imp = True
                    else: pads2[i][ch] = orig
        if not imp: break
    print(f"  P2 step={step:2d}: dp={b2[1]:.5f} dy={b2[2]} dfv={b2[3]:.5f} dlak={b2[4]} dd189={b2[5]:+d} info={good_dd.get(b2[5])} act={b2[6]}")

pads_78_189 = pads1 + pads2
if b2[5] in good_dd:
    ew, toff = good_dd[b2[5]]
    jp_gen.copy_to(st78, g); sj.refresh_base()
    set_rng(seq[(seen[rng78_0] + 4 * ew) % len(seq)])
    for r in range(78, 1096):
        if r <= 189: o = GamePad(*pads_78_189[r - 78])
        else:
            o = base_l22[r]
            if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
        g.step_game(o)
        if r in (189, 382, 642, 978, 1095):
            print(f"  FULL r={r:4d}: L{sj.level}A{sj.area} c={sj.coins:2d} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})")
    for b, sx, sy in l2v["pads"]: g.step_game(GamePad(b, sx, sy))
    print(f"  *** VOLCANO END (ew={ew:+d}f): L{sj.level}A{sj.area} coins={sj.coins} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) ***")
    if sj.level == 22 and sj.area == 2 and sj.coins >= 92:
        out_path = f"{ROOT}/tools/old_star_opt/scout-4/v053_link1_r78_189_FINAL.json"
        json.dump({"extra_walk": ew, "toff": toff, "dd189": b2[5], "r_start": 78, "r_end": 189, "pads_78_189": pads_78_189, "dp189": b2[1], "dy189": b2[2], "dfv189": b2[3]}, open(out_path, "w"))
        print(f"\n*** BOOOOOOM!! 100% END-TO-END 92-COIN L22A2 VOLCANO AT ew={ew:+d}f (TOTAL V053_DELTA={26+ew:+d}f!!) SAVED {out_path}!! ***")
