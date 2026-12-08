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
def get_obj_act(idx): return ctypes.c_int32.from_address(sj.base + jp_core.JP["gObjectPool"] + idx * 0x260 + 0x14c).value
def get_lak(): return ctypes.c_int16.from_address(sj.base + jp_core.JP["gLakituState"] + 0x5c).value

# Exact task-2413 CHECK A reproduction!
for i in range(JP_L22A1 + 579):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
    if i == JP_L22A1 - 1: st0 = jp_gen.copy(g); rng0 = get_rng()
    if i == JP_L22A1 + 511: st512 = jp_gen.copy(g)
t1_pos = sj.pos; t1_yaw = sj.yaw; t1_fv = sj.fvel; t1_act = sj.action; t1_c = sj.coins; t1_lak = get_lak()

pads1 = [list(x) for x in h1["pads1"]]
N1 = len(pads1)

def eval1(pads):
    jp_gen.copy_to(st512, g); sj.refresh_base()
    for b, sx, sy in pads: g.step_game(GamePad(b, sx, sy))
    p = sj.pos
    dp = math.dist(p, t1_pos); dy = abs(s16diff(sj.yaw, t1_yaw)); dfv = abs(sj.fvel - t1_fv)
    dlak = abs(s16diff(get_lak(), t1_lak))
    pen = (5000.0 if (sj.action & 0xfff) != (t1_act & 0xfff) else 0.0) + (5000.0 if sj.coins < t1_c else 0.0)
    return dp + dy * 0.25 + dfv * 50.0 + dlak * 0.2 + pen, dp, dy, dfv, sj.coins

best = eval1(pads1)
for step in (12, 6, 3, 2, 1):
    for _ in range(5):
        imp = False
        for idx in range(N1):
            for ci in (1, 2):
                orig = pads1[idx][ci]
                for delta in (step, -step):
                    nv = max(-128, min(127, orig + delta))
                    if nv == orig: continue
                    pads1[idx][ci] = nv
                    res = eval1(pads1)
                    if res[0] < best[0] - 1e-6: best = res; orig = nv; imp = True
                    else: pads1[idx][ci] = orig
        if not imp: break
print(f"EXACT task-2413 ex1=+2f polish: dp={best[1]:.5f} dy={best[2]} dfv={best[3]:.5f} c={best[4]}")

# Check ALL ew in -4..+6 (actual L6A3 walk frames!) END-TO-END THROUGH l2v["pads"] INTO L22A2 VOLCANO!!
idx0 = seen[rng0]
print("\n=== Scanning actual L6A3 ew in -4..+6 on EXACT dp=0.004 ex1=+2f + l2v ===")
wins = []
for ew in range(-4, 7):
    jp_gen.copy_to(st0, g); sj.refresh_base()
    set_rng(seq[(idx0 + 4 * ew) % len(seq)])
    c495 = c642 = c1095 = 0; mri2 = -1
    for r in range(512):
        g.step_game(base_l22[r])
        if r == 495: c495 = sj.coins
    for b, sx, sy in pads1: g.step_game(GamePad(b, sx, sy))
    for r in range(579, 1096):
        o = base_l22[r]
        if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
        g.step_game(o)
        if r == 642: c642 = sj.coins
        elif r == 978: mri2 = get_obj_act(28)
        elif r == 1095: c1095 = sj.coins
    for b, sx, sy in l2v["pads"]: g.step_game(GamePad(b, sx, sy))
    print(f"  ew={ew:+2d}f (total_delta={28+ew:+d}f): c495={c495} c642={c642} mri2={mri2} c1095={c1095} END=L{sj.level}A{sj.area} c={sj.coins}")
    if sj.level == 22 and sj.area == 2 and sj.coins >= 92:
        wins.append((ew, c495, c642, mri2, c1095, sj.coins))

if wins:
    wins.sort(key=lambda x: x[0])
    ew = wins[0][0]
    out_path = f"{ROOT}/tools/old_star_opt/scout-4/v053_link1_e2_FINAL_92c.json"
    json.dump({"extra_walk": ew, "ex1": 2, "r_start": 512, "r_end_us": 578, "pads1": pads1, "dp": best[1], "dy": best[2], "dfv": best[3], "win": wins[0]}, open(out_path, "w"))
    print(f"\n*** BOOOOOOOOM!! FULL 92-COIN L22A2 VOLCANO WIN AT ew={ew:+d}f (TOTAL V053 DELTA = {28+ew:+d}f!!) SAVED {out_path}!! ***")
else:
    # Check 30 random rng@580 on THIS EXACT dp=0.004 state to see how often BOTH c642>=37 & mri2==3 occur!
    jp_gen.copy_to(st512, g); sj.refresh_base()
    for b, sx, sy in pads1: g.step_game(GamePad(b, sx, sy))
    st580 = jp_gen.copy(g)
    n37 = nm3 = nboth = n92 = 0
    for k in range(30):
        jp_gen.copy_to(st580, g); sj.refresh_base()
        set_rng((0x1111 + k * 0x1337) & 0xffff)
        c642 = 0; mri2 = -1
        for r in range(579, 1096):
            o = base_l22[r]
            if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
            g.step_game(o)
            if r == 642: c642 = sj.coins
            elif r == 978: mri2 = get_obj_act(28)
        for b, sx, sy in l2v["pads"]: g.step_game(GamePad(b, sx, sy))
        if c642 >= 37: n37 += 1
        if mri2 == 3: nm3 += 1
        if c642 >= 37 and mri2 == 3: nboth += 1
        if sj.level == 22 and sj.area == 2 and sj.coins >= 92: n92 += 1
    print(f"\nOracle on EXACT dp=0.004 ex1=+2f (30 random rng@580): c642>=37:{n37}, mri2==3:{nm3}, BOTH:{nboth}, FULL_92c_VOLCANO:{n92}!")
