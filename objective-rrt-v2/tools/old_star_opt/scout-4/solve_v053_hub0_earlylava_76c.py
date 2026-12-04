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
def get_rng(s): return ctypes.c_uint16.from_address(s.base + jp_core.JP["gRandomSeed16"]).value
def get_obj_act(s, idx): return ctypes.c_int32.from_address(s.base + jp_core.JP["gObjectPool"] + idx * 0x260 + 0x14c).value
def get_obj_yaw(s, idx): return ctypes.c_int32.from_address(s.base + jp_core.JP["gObjectPool"] + idx * 0x260 + 0xc8).value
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

# Checkpoint st890 (before jumping off y=554 at r=891 -> landing on lava at r=915!)
# AND record coins in r=890..950 + t950!
jp_gen.copy_to(st512, g); sj.refresh_base()
for b0, sx, sy in p: g.step_game(GamePad(b0, sx, sy))
coin_pts = []; prev_c = sj.coins
for r in range(579, 951):
    g.step_game(base_l22[r])
    if r == 889: st890 = jp_gen.copy(g)
    if 890 <= r <= 950 and sj.coins > prev_c: coin_pts.append((r, sj.pos))
    if r == 950: t950 = (sj.pos, sj.yaw, sj.fvel, sj.action, sj.coins, get_lak(sj))
    prev_c = sj.coins

# Quick scan: jumping 1f earlier (r=890) or holding A shorter on r=891..914 -> lands on lava at r=911..914 (BEFORE Mr.I #2 loads at r=915!)
print("Scanning shorter A-hold on r=891..914 (ZERO EXTRA FRAMES! Lands on lava BEFORE r=915 -> shifts Mr.I #2 roll!!):")
good_cands = []
for drop_a in range(892, 913):
    jp_gen.copy_to(st890, g); sj.refresh_base()
    land_r = None
    for r in range(890, 980):
        o = base_l22[r]
        if drop_a <= r <= 914: o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
        g.step_game(o)
        if r >= 905 and land_r is None and sj.pos[1] < 5.0: land_r = r
        if r == 920: y920 = get_obj_yaw(sj, 28); a920 = get_obj_act(sj, 28)
        if r == 950: dp950 = math.dist(sj.pos, t950[0]); c950 = sj.coins
    m2 = get_obj_act(sj, 28)
    print(f"  drop_A={drop_a}: land_lava=r{land_r} y920={y920:6d} dp950={dp950:6.1f} c950={c950} mri2_979={m2}", flush=True)
    if y920 > 0:
        good_cands.append((dp950, drop_a, land_r, y920))

# Pick the closest drop_A with y920 > 0 (Mr.I #2 turns TOWARD Mario!!) and polish r=890..950 (61 frames, +0f!!) to lock t950!
for dp0, drop_a, land_r, y920 in sorted(good_cands)[:3]:
    print(f"\nPolishing +0f r=890..950 starting from drop_A={drop_a} (land_lava=r{land_r}, y920={y920}) -> lock t950!")
    ps = []
    for r in range(890, 951):
        o = base_l22[r]
        b0 = (o.button & ~0x8000) if (drop_a <= r <= 914) else o.button
        ps.append([b0, o.stick_x, o.stick_y])

    def eval950_win(pps):
        jp_gen.copy_to(st890, g); sj.refresh_base()
        min_ds = [1e9] * len(coin_pts)
        y20 = 0
        for idx, (bb, sx, sy) in enumerate(pps):
            g.step_game(GamePad(bb, sx, sy))
            r = 890 + idx
            if r == 920: y20 = get_obj_yaw(sj, 28)
            mp = sj.pos
            for ci, (_, cp) in enumerate(coin_pts):
                d = math.dist(mp, cp)
                if d < min_ds[ci]: min_ds[ci] = d
        dp = math.dist(sj.pos, t950[0]); dy = abs(s16diff(sj.yaw, t950[1])); dfv = abs(sj.fvel - t950[2])
        dlak = abs(s16diff(get_lak(sj), t950[5]))
        m2_950 = get_obj_act(sj, 28)
        pen = (5000.0 if sj.action != t950[3] else 0.0) + (8000.0 if m2_950 != 2 else 0.0) + (4000.0 if y20 <= 0 else 0.0)
        if sj.coins < t950[4]: pen += 2000.0 * (t950[4] - sj.coins) + 5.0 * sum(min_ds)
        return pen + 5.0 * dp + 0.5 * dy + 50.0 * dfv + 0.2 * dlak, dp, dy, dfv, sj.coins, m2_950, y20

    b = eval950_win(ps)
    print(f"  init: dp950={b[1]:.2f} c={b[4]} m2_950={b[5]} y920={b[6]}")
    for step in (64, 32, 16, 8, 4, 2, 1):
        for _ in range(4):
            imp = False
            for i in range(len(ps)):
                for ch in (1, 2):
                    orig = ps[i][ch]
                    for d in (step, -step):
                        nv = max(-128, min(127, orig + d))
                        if nv == orig: continue
                        ps[i][ch] = nv
                        res = eval950_win(ps)
                        if res[0] < b[0] - 1e-7: b = res; orig = nv; imp = True
                        else: ps[i][ch] = orig
            if not imp: break
        print(f"  step={step:2d}: dp950={b[1]:.5f} dy={b[2]} dfv={b[3]:.5f} c={b[4]} m2_950={b[5]} y920={b[6]}", flush=True)

    # Full replay r=951..1095!
    jp_gen.copy_to(st890, g); sj.refresh_base()
    for bb, sx, sy in ps: g.step_game(GamePad(bb, sx, sy))
    m2 = -1
    for r in range(951, 1096):
        o = base_l22[r]
        if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
        g.step_game(o)
        if r == 978: m2 = get_obj_act(sj, 28)
    print(f"  FULL CHECK +0f drop_A={drop_a}: mri2={m2} c1095={sj.coins} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) yaw={sj.yaw} fv={sj.fvel:.2f} act=0x{sj.action:x}", flush=True)
    if m2 == 3 and sj.coins == 76:
        out = f"{ROOT}/tools/old_star_opt/scout-4/v053_REAL_HALF1_76c.json"
        json.dump({
            "extra_hub": 0, "pads1": p, "r890_end": 950, "pads_890": ps,
            "st1096": {"pos": list(sj.pos), "yaw": sj.yaw, "fv": sj.fvel, "act": sj.action, "lak": get_lak(sj), "coins": sj.coins},
        }, open(out, "w"))
        print(f"\n*** BOOOOOOOOOOOOOOOOOM!! 100% REAL ZERO-RAM-EDIT HUB+0f +0f-LAVA 76-COIN HALF 1!! SAVED {out}!! ***")
        sys.exit(0)
