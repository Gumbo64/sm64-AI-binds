import os, sys, math, ctypes, json
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p53 = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-1/v053_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)
lk = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_lock_r382_mri1_red2.json"))
pab = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_patch_a2b.json"))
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
def get_obj_pos(idx):
    b = sj.base + jp_core.JP["gObjectPool"] + idx * 0x260
    return (ctypes.c_float.from_address(b + 0xa0).value,
            ctypes.c_float.from_address(b + 0xa4).value,
            ctypes.c_float.from_address(b + 0xa8).value)

for i in range(JP_L22A1 + 383):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
    r = i - JP_L22A1
    if r == 188: st189 = jp_gen.copy(g); rng189_0 = get_rng()
    elif r == 264: c264_pos = sj.pos
    elif r == 368: c368_pos = sj.pos
    elif r == 377: c377_pos = sj.pos
    elif r == 382:
        t382_pos = sj.pos; t382_yaw = sj.yaw; t382_fv = sj.fvel; t382_act = sj.action; t382_c = sj.coins; t382_lak = get_lak(); rng382_0 = get_rng()

# Run 189..244 with j=(214..222, 239+5) -> st245!
jp_gen.copy_to(st189, g); sj.refresh_base()
pads_189_244 = []
for r in range(189, 245):
    p = base_l22[r]
    b = p.button & ~0x8000
    if (214 <= r < 222) or (239 <= r < 244): b |= 0x8000
    pads_189_244.append([b, p.stick_x, p.stick_y])
    g.step_game(GamePad(b, p.stick_x, p.stick_y))
st245 = jp_gen.copy(g)

# Initial pads 245..382 (len 138)
pads_245_382 = []
for r in range(245, 383):
    p = base_l22[r]
    b = (p.button & ~0x8000) if r < 264 else p.button
    pads_245_382.append([b, p.stick_x, p.stick_y])
N = len(pads_245_382)

# Check which coins are missed initially!
jp_gen.copy_to(st245, g); sj.refresh_base()
prev_c = 0
for idx, (b, sx, sy) in enumerate(pads_245_382):
    g.step_game(GamePad(b, sx, sy))
    if sj.coins != prev_c:
        print(f"  init coin r={245+idx}: {prev_c}->{sj.coins} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})")
    prev_c = sj.coins
print(f"  init end r=382: c={sj.coins} mri1={get_obj_act(69)} dp={math.dist(sj.pos, t382_pos):.3f} fv={sj.fvel:.4f} (target {t382_fv:.4f})")

def eval_all(ps):
    jp_gen.copy_to(st245, g); sj.refresh_base()
    d264 = 1e9; d368 = 1e9; d377 = 1e9
    for idx, (b, sx, sy) in enumerate(ps):
        g.step_game(GamePad(b, sx, sy))
        r = 245 + idx
        if 262 <= r <= 267:
            d = math.dist(sj.pos, c264_pos)
            if d < d264: d264 = d
        elif 365 <= r <= 371:
            d = math.dist(sj.pos, c368_pos)
            if d < d368: d368 = d
        elif 374 <= r <= 380:
            d = math.dist(sj.pos, c377_pos)
            if d < d377: d377 = d
    dp = math.dist(sj.pos, t382_pos)
    dy = abs(s16diff(sj.yaw, t382_yaw))
    dfv = abs(sj.fvel - t382_fv)
    dlak = abs(s16diff(get_lak(), t382_lak))
    mri1 = get_obj_act(69)
    pen = 0.0
    if sj.action != t382_act: pen += 5000.0
    if mri1 != 3: pen += 5000.0
    if sj.coins < 9:
        pen += 500.0 * (9 - sj.coins) + max(0.0, d264 - 40.0) * 3.0 + max(0.0, d368 - 50.0) * 3.0 + max(0.0, d377 - 50.0) * 3.0
    return pen + dp + 0.1 * dy + 30.0 * dfv + 0.05 * dlak, dp, dy, dfv, dlak, sj.coins, mri1, get_rng()

best = eval_all(pads_245_382)
for step in (64, 32, 16, 8, 4, 2, 1):
    for _ in range(4):
        imp = False
        for i in range(N):
            for ch in (1, 2):
                orig = pads_245_382[i][ch]
                for d in (step, -step):
                    nv = max(-127, min(127, orig + d))
                    if nv == orig: continue
                    pads_245_382[i][ch] = nv
                    res = eval_all(pads_245_382)
                    if res[0] < best[0] - 1e-6:
                        best = res; orig = nv; imp = True
                    else:
                        pads_245_382[i][ch] = orig
        if not imp: break
    print(f"  step={step:2d}: dp={best[1]:.5f} dy={best[2]} dfv={best[3]:.5f} c={best[5]} mri1={best[6]} rng=0x{best[7]:04x}")

dd382 = (seen[best[7]] - seen[rng382_0]) % len(seq)
if dd382 > 30000: dd382 -= len(seq)
print(f"LOCKED j=(214..222,239+5): dp={best[1]:.5f} dy={best[2]} dfv={best[3]:.5f} c={best[5]} mri1={best[6]} dd382={dd382:+d} (mod4={dd382%4})")

pads_189_382 = pads_189_244 + pads_245_382
wins = []
for ew in range(-4, 15):
    jp_gen.copy_to(st189, g); sj.refresh_base()
    set_rng(seq[(seen[rng189_0] + 4 * ew) % len(seq)])
    c382 = c495 = c642 = c1090 = 0; mri2 = -1
    for r in range(189, 1360):
        g.step_game(GamePad(*pads_189_382[r - 189]) if r <= 382 else base_l22[r])
        if r == 382: c382 = sj.coins
        elif r == 495: c495 = sj.coins
        elif r == 642: c642 = sj.coins
        elif r == 978: mri2 = get_obj_act(28)
        elif r == 1090: c1090 = sj.coins
    if sj.level == 22 and sj.area == 2 and sj.coins >= 87 and mri2 == 3 and c1090 >= 71:
        wins.append((ew, c382, c495, c642, mri2, c1090, sj.coins))
        print(f"  *** WINNER!! ew={ew:+2d}f (off={dd382+4*ew:+3d}): c382={c382} c495={c495} c642={c642} mri2={mri2} c1090={c1090} c1359={sj.coins} L22A2 ***")
    elif ew in (-2, -1, 0, 2, 4, 5, 6):
        print(f"  probe ew={ew:+2d}f (off={dd382+4*ew:+3d}): c382={c382} c495={c495} c642={c642} mri2={mri2} c1090={c1090} c1359={sj.coins} L{sj.level}A{sj.area}")

if wins:
    wins.sort(key=lambda x: x[0])
    ew = wins[0][0]
    out_path = f"{ROOT}/tools/old_star_opt/scout-4/v053_link1_87c_mri2dead.json"
    json.dump({"extra_walk": ew, "dd382": dd382, "r_start": 189, "r_end": 382, "pads_189_382": pads_189_382, "dp382": best[1], "dy382": best[2], "dfv382": best[3], "win": wins[0]}, open(out_path, "w"))
    print(f"\n*** BANKED LINK 1 (ew={ew:+d}f, c382={wins[0][1]}, c642={wins[0][3]}, mri2==3, c1090={wins[0][5]}, c1359={wins[0][6]}) -> {out_path}!! ***")
