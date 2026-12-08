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

for i in range(JP_L22A1 + 264):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
    r = i - JP_L22A1
    if r == 188: st189 = jp_gen.copy(g); rng189_0 = get_rng()
    elif r == 263:
        t_pos = sj.pos; t_yaw = sj.yaw; t_fv = sj.fvel; t_act = sj.action; t_lak = get_lak(); rng263_0 = get_rng()

for j1_s, j1_e, j2_s, j2_l in [(214, 222, 239, 5), (216, 224, 243, 3), (214, 222, 240, 5)]:
    pads = []
    for r in range(189, 264):
        p = base_l22[r]
        b = p.button & ~0x8000
        if (j1_s <= r < j1_e) or (j2_s <= r < j2_s + j2_l): b |= 0x8000
        pads.append([b, p.stick_x, p.stick_y])

    def eval263(ps):
        jp_gen.copy_to(st189, g); sj.refresh_base()
        for b, sx, sy in ps: g.step_game(GamePad(b, sx, sy))
        dp = math.dist(sj.pos, t_pos)
        dy = abs(s16diff(sj.yaw, t_yaw))
        dfv = abs(sj.fvel - t_fv)
        dlak = abs(s16diff(get_lak(), t_lak))
        pen = 5000.0 if sj.action != t_act else 0.0
        return pen + dp + 0.1 * dy + 30.0 * dfv + 0.05 * dlak, dp, dy, dfv, dlak, get_rng(), sj.action == t_act

    best = eval263(pads)
    print(f"\n=== j=({j1_s}..{j1_e},{j2_s}+{j2_l}) Init: dp={best[1]:.3f} dy={best[2]} dfv={best[3]:.4f} rng=0x{best[5]:04x} ===")
    N = len(pads)
    for step in (64, 32, 16, 8, 4, 2, 1):
        for _ in range(3):
            imp = False
            for i in range(N):
                for ch in (1, 2):
                    orig = pads[i][ch]
                    for d in (step, -step):
                        nv = max(-127, min(127, orig + d))
                        if nv == orig: continue
                        pads[i][ch] = nv
                        res = eval263(pads)
                        if res[0] < best[0] - 1e-6:
                            best = res; orig = nv; imp = True
                        else:
                            pads[i][ch] = orig
            if not imp: break
    dd263 = (seen[best[5]] - seen[rng263_0]) % len(seq)
    if dd263 > 30000: dd263 -= len(seq)
    print(f"  LOCKED: dp={best[1]:.5f} dy={best[2]} dfv={best[3]:.5f} dlak={best[4]} dd263={dd263:+d} (mod4={dd263%4}) act={best[6]}")

    # Test ALL ew in -4..+10 with VERBATIM base_l22[264:1360]!!
    wins = []
    for ew in range(-4, 11):
        jp_gen.copy_to(st189, g); sj.refresh_base()
        set_rng(seq[(seen[rng189_0] + 4 * ew) % len(seq)])
        c382 = c495 = c642 = c1090 = 0; mri2 = -1
        for r in range(189, 1360):
            g.step_game(GamePad(*pads[r - 189]) if r <= 263 else base_l22[r])
            if r == 382: c382 = sj.coins
            elif r == 495: c495 = sj.coins
            elif r == 642: c642 = sj.coins
            elif r == 978: mri2 = get_obj_act(28)
            elif r == 1090: c1090 = sj.coins
        if sj.level == 22 and sj.area == 2 and sj.coins >= 87 and mri2 == 3 and c1090 >= 71:
            wins.append((ew, c382, c495, c642, mri2, c1090, sj.coins))
            print(f"  *** WINNER! ew={ew:+2d}f (off={dd263+4*ew:+3d}): c382={c382} c495={c495} c642={c642} mri2={mri2} c1090={c1090} c1359={sj.coins} L22A2 ***")
        elif ew == 0:
            print(f"  base ew=0 (off={dd263:+d}): c382={c382} c495={c495} c642={c642} mri2={mri2} c1090={c1090} c1359={sj.coins} L{sj.level}A{sj.area}")
    if wins:
        wins.sort(key=lambda x: (max(0, x[0]), abs(x[0])))
        ew = wins[0][0]
        out_path = f"{ROOT}/tools/old_star_opt/scout-4/v053_link1_87c_mri2dead.json"
        json.dump({"extra_walk": ew, "dd263": dd263, "r_start": 189, "r_end": 263, "pads_189_263": pads, "dp263": best[1], "dy263": best[2], "dfv263": best[3], "win": wins[0]}, open(out_path, "w"))
        print(f"*** BANKED PERFECT LINK 1 (ew={ew:+d}f, ZERO r=264..382 edit!, c1090={wins[0][5]}, mri2==3, c1359={wins[0][6]}): {out_path}!! ***")
        break
