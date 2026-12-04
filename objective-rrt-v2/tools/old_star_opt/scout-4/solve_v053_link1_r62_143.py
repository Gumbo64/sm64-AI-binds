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

for i in range(JP_L22A1 + 144):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
    r = i - JP_L22A1
    if r == 61: st62 = jp_gen.copy(g); rng62_0 = get_rng()
    elif r == 143: t143 = (sj.pos, sj.yaw, sj.fvel, sj.action, get_lak(), get_rng())

idx143_0 = seen[t143[5]]
good_dd = {}
for toff in (-10, -6, 3, -57, -64, -77):
    for ew in range(-4, 5):
        dd = toff - 4 * ew
        if dd not in good_dd or ew < good_dd[dd][0]:
            good_dd[dd] = (ew, toff)

# Scan small stick perturbations on r=62..77 (on stone floor BEFORE r=78 jump!) to find dd143 in good_dd with small dp143!
print("=== Scanning r=62..77 floor yaw shifts -> checking dd143 in good_dd & dp143 ===")
cands = []
for r_lo in (62, 63, 66, 71, 76):
    for r_hi in (66, 72, 77):
        if r_hi < r_lo: continue
        for dsx in range(-60, 61, 15):
            for dsy in range(-60, 61, 15):
                if dsx == 0 and dsy == 0: continue
                jp_gen.copy_to(st62, g); sj.refresh_base()
                for r in range(62, 144):
                    p = base_l22[r]
                    if r_lo <= r <= r_hi:
                        p = GamePad(p.button, max(-127, min(127, p.stick_x + dsx)), max(-127, min(127, p.stick_y + dsy)))
                    g.step_game(p)
                if sj.action != t143[3]: continue
                dd = (seen[get_rng()] - idx143_0) % len(seq)
                if dd > 30000: dd -= len(seq)
                if dd in good_dd:
                    dp = math.dist(sj.pos, t143[0])
                    if dp < 200.0:
                        cands.append((dp, abs(sj.fvel - t143[2]), dd, good_dd[dd][0], r_lo, r_hi, dsx, dsy))

cands.sort(key=lambda x: x[0])
print(f"Found {len(cands)} hits with dd143 in good_dd & same_act & dp143<200u! Top 10:")
for c in cands[:10]:
    print(f"  dp143={c[0]:5.2f} dfv={c[1]:.3f} dd143={c[2]:+4d} (ew={c[3]:+2d}f) r={c[4]}..{c[5]} ds=({c[6]:+d},{c[7]:+d})")

if cands:
    # Polish top candidate on r=62..143 to dp143 < 0.005u, dy=0, dfv=0.00000!
    _, _, dd0, ew0, r_lo, r_hi, dsx, dsy = cands[0]
    pads = []
    for r in range(62, 144):
        p = base_l22[r]
        if r_lo <= r <= r_hi:
            pads.append([p.button, max(-127, min(127, p.stick_x + dsx)), max(-127, min(127, p.stick_y + dsy))])
        else:
            pads.append([p.button, p.stick_x, p.stick_y])

    def eval143(ps):
        jp_gen.copy_to(st62, g); sj.refresh_base()
        for b0, sx, sy in ps: g.step_game(GamePad(b0, sx, sy))
        dp = math.dist(sj.pos, t143[0]); dy = abs(s16diff(sj.yaw, t143[1])); dfv = abs(sj.fvel - t143[2])
        dlak = abs(s16diff(get_lak(), t143[4]))
        dd = (seen[get_rng()] - idx143_0) % len(seq)
        if dd > 30000: dd -= len(seq)
        pen = (5000.0 if sj.action != t143[3] else 0.0) + (50000.0 if dd not in good_dd else 0.0)
        return pen + dp + 0.05 * dy + 25.0 * dfv + 0.05 * dlak, dp, dy, dfv, dlak, dd, sj.action == t143[3]

    b = eval143(pads)
    print(f"\nPolishing top cand: dp={b[1]:.2f} dy={b[2]} dfv={b[3]:.3f} dd143={b[5]:+d} info={good_dd.get(b[5])}")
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
                        if res[0] < b[0] - 1e-6: b = res; orig = nv; imp = True
                        else: pads[i][ch] = orig
            if not imp: break
        print(f"  step={step:2d}: dp={b[1]:.5f} dy={b[2]} dfv={b[3]:.5f} dlak={b[4]} dd143={b[5]:+d} info={good_dd.get(b[5])} act={b[6]}")

    if b[5] in good_dd:
        ew, toff = good_dd[b[5]]
        jp_gen.copy_to(st62, g); sj.refresh_base()
        set_rng(seq[(seen[rng62_0] + 4 * ew) % len(seq)])
        for r in range(62, 1096):
            if r <= 143: o = GamePad(*pads[r - 62])
            else:
                o = base_l22[r]
                if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
            g.step_game(o)
            if r in (143, 189, 382, 642, 978, 1095):
                print(f"  FULL r={r:4d}: L{sj.level}A{sj.area} c={sj.coins:2d} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})")
        for b0, sx, sy in l2v["pads"]: g.step_game(GamePad(b0, sx, sy))
        print(f"  *** VOLCANO END (ew={ew:+d}f): L{sj.level}A{sj.area} coins={sj.coins} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) ***")
        if sj.level == 22 and sj.area == 2 and sj.coins >= 92:
            out_path = f"{ROOT}/tools/old_star_opt/scout-4/v053_link1_r62_143_FINAL.json"
            json.dump({"extra_walk": ew, "toff": toff, "dd143": b[5], "r_start": 62, "r_end": 143, "pads_62_143": pads, "dp143": b[1], "dy143": b[2], "dfv143": b[3]}, open(out_path, "w"))
            print(f"\n*** BOOOOOOM!! 100% END-TO-END 92-COIN L22A2 VOLCANO AT ew={ew:+d}f (TOTAL V053_DELTA={26+ew:+d}f!!) SAVED {out_path}!! ***")
