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

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)

def get_rng(): return ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value
def get_obj_act(idx): return ctypes.c_int32.from_address(sj.base + jp_core.JP["gObjectPool"] + idx * 0x260 + 0x14c).value
def get_lak(): return ctypes.c_int16.from_address(sj.base + jp_core.JP["gLakituState"] + 0x5c).value

for i in range(JP_L22A1 + 496):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
st496 = jp_gen.copy(g)
for r in range(496, 579): g.step_game(base_l22[r])
st578 = jp_gen.copy(g)
t_pos = sj.pos; t_yaw = sj.yaw; t_fv = sj.fvel; t_act = sj.action; t_c = sj.coins; t_lak = get_lak()

oracle_cache = {}
def is_good_rng(rng_val):
    if rng_val in oracle_cache: return oracle_cache[rng_val]
    jp_gen.copy_to(st578, g); sj.refresh_base()
    ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = rng_val
    c642 = 0; mri2 = -1
    for r in range(579, 980):
        g.step_game(base_l22[r])
        if r == 642:
            c642 = sj.coins
            if c642 < 37:
                oracle_cache[rng_val] = False
                return False
        elif r == 978:
            mri2 = get_obj_act(28)
    ok = (c642 >= 37 and mri2 == 3)
    oracle_cache[rng_val] = ok
    return ok

# Build initial pads for j=(511, 539, 558) over r=496..578 (len 83)
def make_j(j1, j2, j3):
    pads = []
    for r in range(496, 579):
        p = base_l22[r]
        b = p.button & ~0x8000
        if r == j1 or r == j2 or r == j2 + 1 or r == j3: b |= 0x8000
        pads.append([b, p.stick_x, p.stick_y])
    return pads

def eval_pads(pads, target_rng=None):
    jp_gen.copy_to(st496, g); sj.refresh_base()
    for b, sx, sy in pads:
        g.step_game(GamePad(b, sx, sy))
    dp = math.dist(sj.pos, t_pos)
    dy = abs(s16diff(sj.yaw, t_yaw))
    dfv = abs(sj.fvel - t_fv)
    dlak = abs(s16diff(get_lak(), t_lak))
    rng = get_rng()
    pen = 0.0
    if sj.action != t_act: pen += 5000.0
    if sj.coins < t_c: pen += 5000.0 * (t_c - sj.coins)
    if target_rng is not None:
        if rng != target_rng:
            if not is_good_rng(rng):
                pen += 50000.0
    score = pen + dp + 0.08 * dy + 25.0 * dfv + 0.02 * dlak
    return score, dp, dy, dfv, dlak, sj.coins, rng, sj.action == t_act

pads = make_j(511, 539, 558)
best = eval_pads(pads, 0xd284)
print(f"Init j=(511,539,558): score={best[0]:.3f} dp={best[1]:.3f} dy={best[2]} dfv={best[3]:.4f} dlak={best[4]} c={best[5]} rng=0x{best[6]:04x} act={best[7]}")

N = len(pads)
for step in (64, 32, 16, 8, 4, 2, 1):
    for rnd in range(4):
        improved = False
        for i in range(N):
            for ch in (1, 2):
                orig = pads[i][ch]
                for delta in (step, -step):
                    nv = max(-127, min(127, orig + delta))
                    if nv == orig: continue
                    pads[i][ch] = nv
                    res = eval_pads(pads, best[6])
                    if res[0] < best[0] - 1e-6:
                        best = res
                        orig = nv
                        improved = True
                    else:
                        pads[i][ch] = orig
        if not improved: break
    print(f"  step={step:2d}: dp={best[1]:.5f} dy={best[2]} dfv={best[3]:.5f} dlak={best[4]} c={best[5]} rng=0x{best[6]:04x} act={best[7]}")

# Verify full rollout r=496..1359!
jp_gen.copy_to(st496, g); sj.refresh_base()
for r in range(496, 1360):
    if r <= 578:
        b, sx, sy = pads[r - 496]
        g.step_game(GamePad(b, sx, sy))
    else:
        g.step_game(base_l22[r])
    if r in (578, 635, 642, 684, 708, 885, 978, 1090, 1185, 1359):
        print(f"  FULL r={r:4d}: L{sj.level}A{sj.area} c={sj.coins:2d} mri2={get_obj_act(28)} act=0x{sj.action:8x} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})")

if sj.level == 22 and sj.area == 2 and sj.coins >= 87:
    out = {"r_start": 496, "r_end": 578, "pads": pads, "dp": best[1], "dy": best[2], "dfv": best[3], "rng578": best[6], "coins_volcano": sj.coins}
    out_path = f"{ROOT}/tools/old_star_opt/scout-4/v053_patch_r496_87c_zero.json"
    json.dump(out, open(out_path, "w"))
    print(f"SAVED {out_path}!")
