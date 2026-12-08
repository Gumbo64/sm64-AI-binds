import os, sys, math, ctypes, json, time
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

# Get st189 and target JP[382]
for i in range(JP_L22A1 + 383):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
    r = i - JP_L22A1
    if r == 188: st189 = jp_gen.copy(g); rng189_0 = get_rng()
    elif r == 382:
        t382_pos = sj.pos; t382_yaw = sj.yaw; t382_fv = sj.fvel; t382_act = sj.action; t382_c = sj.coins; t382_lak = get_lak(); rng382_0 = get_rng()

# Build st264 from j=(216+10, 237+1) at ew=0
jp_gen.copy_to(st189, g); sj.refresh_base()
pads_189 = []
for r in range(189, 264):
    p = base_l22[r]
    b = p.button & ~0x8000
    if (216 <= r < 226) or (r == 237): b |= 0x8000
    pads_189.append([b, p.stick_x, p.stick_y])
    g.step_game(GamePad(b, p.stick_x, p.stick_y))
st264 = jp_gen.copy(g)

# Polish r=264..382 to lock JP[382] WITH EXACT c==9 AND mri1==3!
# Note: track coin delta at r=264..382! Where did c=8 miss 1 coin? Probably on r=264..330 (coin ring!).
# So enforce sj.coins >= 9 with strong penalty 5000!
pads_264 = [list(x) for x in lk["pads"]]
N = len(pads_264)

def eval382(ps):
    jp_gen.copy_to(st264, g); sj.refresh_base()
    for b, sx, sy in ps: g.step_game(GamePad(b, sx, sy))
    dp = math.dist(sj.pos, t382_pos)
    dy = abs(s16diff(sj.yaw, t382_yaw))
    dfv = abs(sj.fvel - t382_fv)
    dlak = abs(s16diff(get_lak(), t382_lak))
    mri1 = get_obj_act(69)
    pen = 0.0
    if sj.action != t382_act: pen += 5000.0
    if mri1 != 3: pen += 5000.0
    if sj.coins < t382_c: pen += 5000.0 * (t382_c - sj.coins)
    return pen + dp + 0.1 * dy + 30.0 * dfv + 0.05 * dlak, dp, dy, dfv, dlak, sj.coins, mri1, get_rng()

best = eval382(pads_264)
print(f"Init382: dp={best[1]:.2f} dy={best[2]} dfv={best[3]:.3f} c={best[5]} mri1={best[6]} rng=0x{best[7]:04x}")
for step in (64, 32, 16, 8, 4, 2, 1):
    for _ in range(4):
        imp = False
        for i in range(N):
            for ch in (1, 2):
                orig = pads_264[i][ch]
                for d in (step, -step):
                    nv = max(-127, min(127, orig + d))
                    if nv == orig: continue
                    pads_264[i][ch] = nv
                    res = eval382(pads_264)
                    if res[0] < best[0] - 1e-6:
                        best = res; orig = nv; imp = True
                    else:
                        pads_264[i][ch] = orig
        if not imp: break
    print(f"  step={step:2d}: dp={best[1]:.5f} dy={best[2]} dfv={best[3]:.5f} c={best[5]} mri1={best[6]} rng=0x{best[7]:04x}")

# Measure exact LFSR shift of (pads_189 + pads_264) relative to base rng382_0!
dd_actual = (seen[best[7]] - seen[rng382_0]) % len(seq)
if dd_actual > 30000: dd_actual -= len(seq)
print(f"\nActual dd382 at ew=0: {dd_actual:+d} (mod4={dd_actual%4}), c382={best[5]}, mri1={best[6]}")

# Now test ALL ew in -4..+14 (hub_off = 4*ew) on the ACTUAL full run from st189!
print("\n=== Scanning actual L6A3 ew in -4..+14 on locked r=189..382 ===")
wins = []
for ew in range(-4, 15):
    jp_gen.copy_to(st189, g); sj.refresh_base()
    set_rng(seq[(seen[rng189_0] + 4 * ew) % len(seq)])
    c495 = c642 = c1090 = 0; mri2 = -1
    for r in range(189, 1360):
        if r <= 263: g.step_game(GamePad(*pads_189[r - 189]))
        elif r <= 382: g.step_game(GamePad(*pads_264[r - 264]))
        else: g.step_game(base_l22[r])
        if r == 495: c495 = sj.coins
        elif r == 642: c642 = sj.coins
        elif r == 978: mri2 = get_obj_act(28)
        elif r == 1090: c1090 = sj.coins
    if sj.coins >= 87 and sj.level == 22 and sj.area == 2:
        wins.append((ew, c495, c642, mri2, c1090, sj.coins))
        print(f"  WIN! ew={ew:+2d}f (dd382+4*ew={dd_actual+4*ew:+3d}): c495={c495} c642={c642} mri2@978={mri2} c1090={c1090} c1359={sj.coins} L22A2")
    elif ew in (0, 2, 4, 6, 8):
        print(f"  ew={ew:+2d}f (off={dd_actual+4*ew:+3d}): c495={c495} c642={c642} mri2@978={mri2} c1090={c1090} c1359={sj.coins} L{sj.level}A{sj.area}")

if wins:
    # Pick smallest ew with mri2 == 3 and c1090 == 71!
    best_w = sorted([w for w in wins if w[3] == 3 and w[4] >= 71], key=lambda x: x[0])
    if best_w:
        ew = best_w[0][0]
        out_path = f"{ROOT}/tools/old_star_opt/scout-4/v053_link1_87c_mri2dead.json"
        json.dump({"extra_walk": ew, "dd382": dd_actual, "pads_189_263": pads_189, "pads_264_382": pads_264, "dp382": best[1], "dy382": best[2], "dfv382": best[3], "win": best_w[0]}, open(out_path, "w"))
        print(f"\n*** SAVED EXACT LINK 1 (ew={ew:+d}f, 87c + mri2==3): {out_path}!! ***")
