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

for i in range(JP_L22A1 + 383):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
    r = i - JP_L22A1
    if r == 188: st189 = jp_gen.copy(g); rng189_0 = get_rng()
    elif r == 264: c264_pos = sj.pos
    elif r == 275:
        t275_pos = sj.pos; t275_yaw = sj.yaw; t275_fv = sj.fvel; t275_act = sj.action; t275_lak = get_lak(); rng275_0 = get_rng()
    elif r == 382:
        t382_pos = sj.pos; t382_yaw = sj.yaw; t382_fv = sj.fvel; t382_act = sj.action; t382_lak = get_lak(); rng382_0 = get_rng()

idx275_0 = seen[rng275_0]
idx382_0 = seen[rng382_0]
good_dd = {}
for toff in (-10, -6, 3, -57, -64, -77):
    for ew in range(-4, 7):
        dd = toff - 4 * ew
        if dd not in good_dd or ew < good_dd[dd][0]:
            good_dd[dd] = (ew, toff)

# Try 3 seeds: (214..222, 239+5), (214..222, 240+5), (216..224, 243+3)
for j1_s, j1_e, j2_s, j2_l in [(214, 222, 239, 5), (214, 222, 240, 5), (216, 224, 243, 3)]:
    jp_gen.copy_to(st189, g); sj.refresh_base()
    pads_189_244 = []
    for r in range(189, 245):
        p = base_l22[r]
        b = p.button & ~0x8000
        if (j1_s <= r < j1_e) or (j2_s <= r < j2_s + j2_l): b |= 0x8000
        pads_189_244.append([b, p.stick_x, p.stick_y])
        g.step_game(GamePad(b, p.stick_x, p.stick_y))
    st245 = jp_gen.copy(g)

    # Phase 1: Polish r=245..285 (41 frames!) to lock JP[285] with c==5 and NO rng lock yet!
    # Wait: lock JP[275] directly (31 frames)!
    pads_245_275 = []
    for r in range(245, 276):
        p = base_l22[r]
        b = (p.button & ~0x8000) if r < 264 else p.button
        pads_245_275.append([b, p.stick_x, p.stick_y])

    def eval275(ps, use_rng=False):
        jp_gen.copy_to(st245, g); sj.refresh_base()
        d264 = 1e9
        for idx, (b, sx, sy) in enumerate(ps):
            g.step_game(GamePad(b, sx, sy))
            if 17 <= idx <= 22:
                d = math.dist(sj.pos, c264_pos)
                if d < d264: d264 = d
        dp = math.dist(sj.pos, t275_pos)
        dy = abs(s16diff(sj.yaw, t275_yaw))
        dfv = abs(sj.fvel - t275_fv)
        dd = (seen[get_rng()] - idx275_0) % len(seq)
        if dd > 30000: dd -= len(seq)
        pen = 0.0
        if sj.action != t275_act: pen += 5000.0
        if sj.coins < 5: pen += 500.0 * (5 - sj.coins) + 5.0 * d264
        if use_rng and dd not in good_dd: pen += 50000.0
        return pen + dp + 0.1 * dy + 30.0 * dfv, dp, dy, dfv, sj.coins, dd

    best = eval275(pads_245_275, False)
    for step in (64, 32, 16, 8, 4, 2, 1):
        for _ in range(3):
            imp = False
            for i in range(len(pads_245_275)):
                for ch in (1, 2):
                    orig = pads_245_275[i][ch]
                    for d in (step, -step):
                        nv = max(-127, min(127, orig + d))
                        if nv == orig: continue
                        pads_245_275[i][ch] = nv
                        res = eval275(pads_245_275, False)
                        if res[0] < best[0] - 1e-6:
                            best = res; orig = nv; imp = True
                        else:
                            pads_245_275[i][ch] = orig
            if not imp: break
    print(f"\nj=({j1_s}..{j1_e},{j2_s}+{j2_l}) Phase1 JP[275]: dp={best[1]:.4f} dy={best[2]} dfv={best[3]:.4f} c275={best[4]} dd275={best[5]:+d} (mod4={best[5]%4})")

    # Now append verbatim lk[12:] (r=276..382) and check JP[382]!
    pads_276_382 = [list(x) for x in lk["pads"][12:]]
    jp_gen.copy_to(st245, g); sj.refresh_base()
    for b, sx, sy in pads_245_275: g.step_game(GamePad(b, sx, sy))
    st276 = jp_gen.copy(g)
    for b, sx, sy in pads_276_382: g.step_game(GamePad(b, sx, sy))
    dd382 = (seen[get_rng()] - idx382_0) % len(seq)
    if dd382 > 30000: dd382 -= len(seq)
    print(f"  Before Phase2 JP[382]: dp={math.dist(sj.pos, t382_pos):.3f} c={sj.coins} mri1={get_obj_act(69)} dd382={dd382:+d} (mod4={dd382%4})")

    # Phase 2: Polish r=276..382 (mostly solid ground!) to exact JP[382], c==9, mri1==3!
    def eval382(ps):
        jp_gen.copy_to(st276, g); sj.refresh_base()
        for b, sx, sy in ps: g.step_game(GamePad(b, sx, sy))
        dp = math.dist(sj.pos, t382_pos)
        dy = abs(s16diff(sj.yaw, t382_yaw))
        dfv = abs(sj.fvel - t382_fv)
        dlak = abs(s16diff(get_lak(), t382_lak))
        mri1 = get_obj_act(69)
        pen = 0.0
        if sj.action != t382_act: pen += 5000.0
        if mri1 != 3: pen += 5000.0
        if sj.coins < 9: pen += 5000.0 * (9 - sj.coins)
        return pen + dp + 0.1 * dy + 30.0 * dfv + 0.05 * dlak, dp, dy, dfv, sj.coins, mri1, get_rng()

    b2 = eval382(pads_276_382)
    for step in (32, 16, 8, 4, 2, 1):
        for _ in range(3):
            imp = False
            for i in range(len(pads_276_382)):
                for ch in (1, 2):
                    orig = pads_276_382[i][ch]
                    for d in (step, -step):
                        nv = max(-127, min(127, orig + d))
                        if nv == orig: continue
                        pads_276_382[i][ch] = nv
                        res = eval382(pads_276_382)
                        if res[0] < b2[0] - 1e-6:
                            b2 = res; orig = nv; imp = True
                        else:
                            pads_276_382[i][ch] = orig
            if not imp: break
    dd382 = (seen[b2[6]] - idx382_0) % len(seq)
    if dd382 > 30000: dd382 -= len(seq)
    print(f"  Phase2 LOCKED JP[382]: dp={b2[1]:.5f} dy={b2[2]} dfv={b2[3]:.5f} c={b2[4]} mri1={b2[5]} dd382={dd382:+d} (mod4={dd382%4})")

    if b2[4] == 9 and b2[5] == 3 and b2[1] < 0.05:
        pads_189_382 = pads_189_244 + pads_245_275 + pads_276_382
        wins = []
        for ew in range(-4, 15):
            jp_gen.copy_to(st189, g); sj.refresh_base()
            set_rng(seq[(seen[rng189_0] + 4 * ew) % len(seq)])
            c495 = c642 = c1090 = 0; mri2 = -1
            for r in range(189, 1360):
                g.step_game(GamePad(*pads_189_382[r - 189]) if r <= 382 else base_l22[r])
                if r == 495: c495 = sj.coins
                elif r == 642: c642 = sj.coins
                elif r == 978: mri2 = get_obj_act(28)
                elif r == 1090: c1090 = sj.coins
            if sj.level == 22 and sj.area == 2 and sj.coins >= 87 and mri2 == 3 and c1090 >= 71:
                wins.append((ew, c495, c642, mri2, c1090, sj.coins))
                print(f"  *** WINNER!! ew={ew:+2d}f (off={dd382+4*ew:+3d}): c495={c495} c642={c642} mri2={mri2} c1090={c1090} c1359={sj.coins} L22A2 ***")
        if wins:
            wins.sort(key=lambda x: x[0])
            ew = wins[0][0]
            out_path = f"{ROOT}/tools/old_star_opt/scout-4/v053_link1_87c_mri2dead.json"
            json.dump({"extra_walk": ew, "dd382": dd382, "r_start": 189, "r_end": 382, "pads_189_382": pads_189_382, "dp382": b2[1], "dy382": b2[2], "dfv382": b2[3], "win": wins[0]}, open(out_path, "w"))
            print(f"*** BANKED PERFECT LINK 1 (ew={ew:+d}f, dp={b2[1]:.5f}, c642={wins[0][2]}, mri2==3, c1090={wins[0][4]}, c1359={wins[0][5]}) -> {out_path}!! ***")
            break
