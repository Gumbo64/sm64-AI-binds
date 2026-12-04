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
def get_obj_act(idx): return ctypes.c_int32.from_address(sj.base + jp_core.JP["gObjectPool"] + idx * 0x260 + 0x14c).value
def get_obj_tmr(idx): return ctypes.c_int32.from_address(sj.base + jp_core.JP["gObjectPool"] + idx * 0x260 + 0x154).value
def get_lak(): return ctypes.c_int16.from_address(sj.base + jp_core.JP["gLakituState"] + 0x5c).value

for i in range(JP_L22A1 + 383):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
    r = i - JP_L22A1
    if r == 188: st189 = jp_gen.copy(g); rng189_0 = get_rng()
    elif r == 264: c264_pos = sj.pos
    elif r == 275: t275 = (sj.pos, sj.yaw, sj.fvel, sj.action)
    elif r == 382:
        t382 = (sj.pos, sj.yaw, sj.fvel, sj.action, get_lak(), get_obj_tmr(69), get_rng())

idx382_0 = seen[t382[6]]
print(f"Base JP[382]: mri1_tmr={t382[5]} rng382_0=0x{t382[6]:04x}")

# Test several jump patterns on r=189..263 (all with Phase 1 c275=5 + Phase 2 exact JP[382] + mri1_tmr==45!)
seeds = [
    (213, 225, 242, 3),
    (213, 226, 242, 3),
    (213, 224, 242, 3),
    (213, 227, 242, 3),
    (213, 225, 242, 4),
    (213, 225, 242, 2),
]

for j1_s, j1_e, j2_s, j2_l in seeds:
    pads_189_275 = []
    for r in range(189, 276):
        p = base_l22[r]
        b = p.button & ~0x8000 if r < 264 else p.button
        if r < 264 and ((j1_s <= r < j1_e) or (j2_s <= r < j2_s + j2_l)): b |= 0x8000
        pads_189_275.append([b, p.stick_x, p.stick_y])

    def eval275(ps):
        jp_gen.copy_to(st189, g); sj.refresh_base()
        d264 = 1e9
        for idx, (b, sx, sy) in enumerate(ps):
            g.step_game(GamePad(b, sx, sy))
            if 262 <= 189 + idx <= 267:
                d = math.dist(sj.pos, c264_pos)
                if d < d264: d264 = d
        dp = math.dist(sj.pos, t275[0]); dy = abs(s16diff(sj.yaw, t275[1])); dfv = abs(sj.fvel - t275[2])
        pen = (5000.0 if sj.action != t275[3] else 0.0) + (500.0 * (5 - sj.coins) + 5.0 * d264 if sj.coins < 5 else 0.0)
        return pen + dp + 0.1 * dy + 30.0 * dfv, dp, sj.coins

    b1 = eval275(pads_189_275)
    for step in (64, 32, 16, 8, 4, 2, 1):
        for _ in range(2):
            imp = False
            for i in range(len(pads_189_275)):
                for ch in (1, 2):
                    orig = pads_189_275[i][ch]
                    for d in (step, -step):
                        nv = max(-127, min(127, orig + d))
                        if nv == orig: continue
                        pads_189_275[i][ch] = nv
                        res = eval275(pads_189_275)
                        if res[0] < b1[0] - 1e-6: b1 = res; orig = nv; imp = True
                        else: pads_189_275[i][ch] = orig
            if not imp: break
    if b1[2] < 5:
        print(f"j=({j1_s}..{j1_e},{j2_s}+{j2_l}): Phase1 c275={b1[2]} skip")
        continue

    jp_gen.copy_to(st189, g); sj.refresh_base()
    for b, sx, sy in pads_189_275: g.step_game(GamePad(b, sx, sy))
    st276 = jp_gen.copy(g)
    pads_276_382 = [list(x) for x in lk["pads"][12:]]

    def eval382(ps):
        jp_gen.copy_to(st276, g); sj.refresh_base()
        for b, sx, sy in ps: g.step_game(GamePad(b, sx, sy))
        dp = math.dist(sj.pos, t382[0]); dy = abs(s16diff(sj.yaw, t382[1])); dfv = abs(sj.fvel - t382[2])
        dlak = abs(s16diff(get_lak(), t382[4]))
        mri1 = get_obj_act(69); mri1_t = get_obj_tmr(69)
        pen = (5000.0 if sj.action != t382[3] else 0.0) + (5000.0 if mri1 != 3 else 0.0) + (5000.0 * max(0, 9 - sj.coins))
        pen += 500.0 * abs(mri1_t - t382[5])
        return pen + 5.0 * dp + 0.5 * dy + 50.0 * dfv + 0.1 * dlak, dp, dy, dfv, sj.coins, mri1, mri1_t, get_rng()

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
                        if res[0] < b2[0] - 1e-6: b2 = res; orig = nv; imp = True
                        else: pads_276_382[i][ch] = orig
            if not imp: break

    dd382 = (seen[b2[7]] - idx382_0) % len(seq)
    if dd382 > 30000: dd382 -= len(seq)
    print(f"j=({j1_s}..{j1_e},{j2_s}+{j2_l}): dp382={b2[1]:.5f} dy={b2[2]} dfv={b2[3]:.5f} c={b2[4]} mri1={b2[5]} tmr={b2[6]} dd382={dd382:+d} (mod4={dd382%4})")
    if b2[4] < 9 or b2[5] != 3 or b2[1] > 0.05: continue

    pads_189_382 = pads_189_275 + pads_276_382
    # Test ALL ew in -4..+6 END-TO-END THROUGH l2v["pads"] INTO L22A2 VOLCANO!!
    best_win = None
    for ew in range(-4, 7):
        jp_gen.copy_to(st189, g); sj.refresh_base()
        set_rng(seq[(seen[rng189_0] + 4 * ew) % len(seq)])
        c642 = c1095 = 0; mri2 = -1
        for r in range(189, 1096):
            if r <= 382: o = GamePad(*pads_189_382[r - 189])
            else:
                o = base_l22[r]
                if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
            g.step_game(o)
            if r == 642: c642 = sj.coins
            elif r == 978: mri2 = get_obj_act(28)
            elif r == 1095: c1095 = sj.coins
        for b, sx, sy in l2v["pads"]:
            g.step_game(GamePad(b, sx, sy))
        if sj.level == 22 and sj.area == 2 and sj.coins >= 92:
            print(f"  *** FULL 92c VOLCANO WIN!! ew={ew:+2d}f c642={c642} mri2={mri2} c1095={c1095} VOLCANO_C={sj.coins} (TOTAL V053_delta={26+ew:+d}f!!) ***")
            if best_win is None or ew < best_win[0]:
                best_win = (ew, c642, mri2, c1095, sj.coins)
        elif c642 >= 37 or c1095 >= 75:
            print(f"    near ew={ew:+2d}f: c642={c642} mri2={mri2} c1095={c1095} end=L{sj.level}A{sj.area} c={sj.coins}")

    if best_win is not None and best_win[0] <= 4:
        out_path = f"{ROOT}/tools/old_star_opt/scout-4/v053_link1_FINAL_92c.json"
        json.dump({"extra_walk": best_win[0], "j": [j1_s, j1_e, j2_s, j2_l], "pads_189_382": pads_189_382, "dp382": b2[1], "mri1_tmr": b2[6], "win": best_win}, open(out_path, "w"))
        print(f"\n*** JACKPOT!! SAVED LINK 1 + LINK 2 92-COIN VOLCANO SOLUTION (ew={best_win[0]:+d}f, TOTAL DELTA={26+best_win[0]:+d}f <= +30f!!): {out_path}!! ***")
        break
