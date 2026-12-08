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

# Checkpoint st915 & record coin positions in r=915..950 + target t950!
jp_gen.copy_to(st512, g); sj.refresh_base()
for b0, sx, sy in p: g.step_game(GamePad(b0, sx, sy))
coin_pts = []; prev_c = sj.coins
for r in range(579, 951):
    g.step_game(base_l22[r])
    if r == 914: st915 = jp_gen.copy(g)
    if 915 <= r <= 950 and sj.coins > prev_c:
        coin_pts.append((r, sj.pos))
    if r == 950: t950 = (sj.pos, sj.yaw, sj.fvel, sj.action, sj.coins, get_lak(sj), get_rng(sj))
    prev_c = sj.coins
print(f"Base r=950: c={t950[4]} act=0x{t950[3]:x} rng950=0x{t950[6]:04x} coins_in_915_950={len(coin_pts)}")

# Try d_l = 1, 2, 3, 4 extra frames on lava at r=915 (staying on lava for 1+d_l frames -> shifts RNG!)
for d_l in (1, 2, 3, 4):
    # Insert d_l frames of non-jump lava ride right after r=915!
    ps = [[base_l22[915].button & ~0x8000, base_l22[915].stick_x, base_l22[915].stick_y] for _ in range(1 + d_l)]
    for r in range(916, 951):
        ps.append([base_l22[r].button, base_l22[r].stick_x, base_l22[r].stick_y])

    def eval950(pps):
        jp_gen.copy_to(st915, g); sj.refresh_base()
        min_ds = [1e9] * len(coin_pts)
        for bb, sx, sy in pps:
            g.step_game(GamePad(bb, sx, sy))
            mp = sj.pos
            for ci, (_, cp) in enumerate(coin_pts):
                d = math.dist(mp, cp)
                if d < min_ds[ci]: min_ds[ci] = d
        dp = math.dist(sj.pos, t950[0]); dy = abs(s16diff(sj.yaw, t950[1])); dfv = abs(sj.fvel - t950[2])
        dlak = abs(s16diff(get_lak(sj), t950[5]))
        pen = (5000.0 if sj.action != t950[3] else 0.0)
        if sj.coins < t950[4]: pen += 2000.0 * (t950[4] - sj.coins) + 5.0 * sum(min_ds)
        return pen + 5.0 * dp + 0.5 * dy + 50.0 * dfv + 0.2 * dlak, dp, dy, dfv, sj.coins, get_rng(sj)

    b = eval950(ps)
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
                        res = eval950(ps)
                        if res[0] < b[0] - 1e-7: b = res; orig = nv; imp = True
                        else: ps[i][ch] = orig
            if not imp: break
    # Full replay r=951..1095!
    jp_gen.copy_to(st915, g); sj.refresh_base()
    for bb, sx, sy in ps: g.step_game(GamePad(bb, sx, sy))
    m2 = -1
    for r in range(951, 1096):
        o = base_l22[r]
        if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
        g.step_game(o)
        if r == 978: m2 = get_obj_act(sj, 28)
    print(f"  d_l=+{d_l}f: dp950={b[1]:.5f} dy={b[2]} dfv={b[3]:.5f} c950={b[4]} rng950=0x{b[5]:04x} -> mri2={m2} c1095={sj.coins} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) yaw={sj.yaw}", flush=True)
    if b[1] < 0.1 and b[4] == t950[4] and m2 == 3 and sj.coins == 76:
        out = f"{ROOT}/tools/old_star_opt/scout-4/v053_REAL_HALF1_76c.json"
        json.dump({
            "extra_hub": 0, "extra_lava": d_l, "pads1": p, "r915_end": 950, "pads_915": ps,
            "st1096": {"pos": list(sj.pos), "yaw": sj.yaw, "fv": sj.fvel, "act": sj.action, "lak": get_lak(sj), "coins": sj.coins},
        }, open(out, "w"))
        print(f"\n*** BOOOOOOOOOOOOOOOOOM!! 100% REAL ZERO-RAM-EDIT HUB+0f + LAVA+{d_l}f -> 76-COIN HALF 1!! SAVED {out}!! ***")
        sys.exit(0)
