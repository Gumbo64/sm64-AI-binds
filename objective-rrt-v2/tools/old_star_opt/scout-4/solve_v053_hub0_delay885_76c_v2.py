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

# Get exact coin timeline in r=885..1095 for base (where c785=46, c1095=71 without mri2!)
jp_gen.copy_to(st512, g); sj.refresh_base()
for b0, sx, sy in p: g.step_game(GamePad(b0, sx, sy))
ref_c = []; prev_c = sj.coins
for r in range(579, 1096):
    o = base_l22[r]
    if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
    g.step_game(o)
    if r == 884: st885 = jp_gen.copy(g)
    if r >= 885 and sj.coins > prev_c: ref_c.append((r, sj.coins - prev_c, sj.pos))
    if r == 950: t950 = (sj.pos, sj.yaw, sj.fvel, sj.action, sj.coins, get_lak(sj))
    prev_c = sj.coins
print("ref coins in 885..1095:", [(r, dc) for r, dc, _ in ref_c])

# Compare OUT OF THE BOX delay+1f coin timeline!
ps = [[0, base_l22[885].stick_x, base_l22[885].stick_y]] + [[base_l22[r].button, base_l22[r].stick_x, base_l22[r].stick_y] for r in range(885, 951)]
jp_gen.copy_to(st885, g); sj.refresh_base()
got_c = []; prev_c = sj.coins
for idx, (bb, sx, sy) in enumerate(ps):
    g.step_game(GamePad(bb, sx, sy))
    if sj.coins > prev_c: got_c.append((884 + idx, sj.coins - prev_c))
    prev_c = sj.coins
for r in range(951, 1096):
    o = base_l22[r]
    if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
    g.step_game(o)
    if sj.coins > prev_c: got_c.append((r, sj.coins - prev_c))
    prev_c = sj.coins
print("OOTB delay+1f coins in 885..1095:", got_c)

# Polish ps (r=885..950, len=67) with HIGH yaw weight (dy*5.0) + exact t950 lock so dy==0, dp<0.005u -> ALL coins collected -> c1095==76!!
c_885_950 = [(r, pos) for r, _, pos in ref_c if r <= 950]
def eval950(pps):
    jp_gen.copy_to(st885, g); sj.refresh_base()
    min_ds = [1e9] * len(c_885_950)
    for bb, sx, sy in pps:
        g.step_game(GamePad(bb, sx, sy))
        mp = sj.pos
        for ci, (_, cp) in enumerate(c_885_950):
            d = math.dist(mp, cp)
            if d < min_ds[ci]: min_ds[ci] = d
    dp = math.dist(sj.pos, t950[0]); dy = abs(s16diff(sj.yaw, t950[1])); dfv = abs(sj.fvel - t950[2])
    dlak = abs(s16diff(get_lak(sj), t950[5]))
    m2_950 = get_obj_act(sj, 28)
    pen = (5000.0 if sj.action != t950[3] else 0.0) + (8000.0 if m2_950 != 2 else 0.0)
    if sj.coins < t950[4]: pen += 2000.0 * (t950[4] - sj.coins) + 5.0 * sum(min_ds)
    return pen + 5.0 * dp + 5.0 * dy + 100.0 * dfv + 0.5 * dlak, dp, dy, dfv, sj.coins, m2_950

b = eval950(ps)
for step in (32, 16, 8, 4, 2, 1):
    for _ in range(4):
        imp = False
        for i in range(len(ps)):
            for ch in (1, 2):
                orig = ps[i][ch]
                for d in (step, -step):
                    nv = max(-128, min(127, orig + d))
                    if nv == orig: continue
                    ps[i][ch] = nv
                    res = eval950(ps)
                    if res[0] < b[0] - 1e-7: b = res; orig = nv; imp = True
                    else: ps[i][ch] = orig
        if not imp: break
    print(f"  step={step:2d}: dp950={b[1]:.5f} dy={b[2]} dfv={b[3]:.5f} c950={b[4]} m2_950={b[5]}", flush=True)

# Full check r=951..1095 + show WHICH coins were collected!
jp_gen.copy_to(st885, g); sj.refresh_base()
for bb, sx, sy in ps: g.step_game(GamePad(bb, sx, sy))
prev_c = sj.coins; got2 = []
for r in range(951, 1096):
    o = base_l22[r]
    if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
    g.step_game(o)
    if sj.coins > prev_c: got2.append((r, sj.coins - prev_c))
    if r == 978: m2_978 = get_obj_act(sj, 28)
    prev_c = sj.coins
print(f"POLISHED delay+1f (dy=0): m2_978={m2_978} c1095={sj.coins} got951..1095={got2} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) yaw={sj.yaw} fv={sj.fvel:.2f} act=0x{sj.action:x}")
if m2_978 == 3 and sj.coins == 76:
    out = f"{ROOT}/tools/old_star_opt/scout-4/v053_REAL_HALF1_76c.json"
    json.dump({
        "extra_hub": 0, "extra_885": 1, "pads1": p, "r885_end": 950, "pads_885": ps,
        "st1096": {"pos": list(sj.pos), "yaw": sj.yaw, "fv": sj.fvel, "act": sj.action, "lak": get_lak(sj), "coins": sj.coins},
    }, open(out, "w"))
    print(f"\n*** BOOOOOOOOOOOOOOOOOM!! 100% REAL ZERO-RAM-EDIT HUB+0f +1f@885 -> 76-COIN HALF 1!! SAVED {out}!! ***")
