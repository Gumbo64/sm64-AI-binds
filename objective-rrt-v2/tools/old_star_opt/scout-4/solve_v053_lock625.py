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

# Inspect r=575..635 on base_l22 to pick the best flat-ground lock point (e.g. r=625 or r=630)
for r in range(496, 636):
    g.step_game(base_l22[r])
    if r >= 575 and (r % 5 == 0 or r in (578, 620, 625, 628, 630, 632, 633)):
        p = base_l22[r]
        print(f"  base r={r}: btn=0x{p.button:04x} c={sj.coins} act=0x{sj.action:8x} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.1f}")

# Let's pick R_END = 628 (or 620) — check first!
R_END = 625
jp_gen.copy_to(st496, g); sj.refresh_base()
for r in range(496, R_END + 1): g.step_game(base_l22[r])
st_end = jp_gen.copy(g)
t_pos = sj.pos; t_yaw = sj.yaw; t_fv = sj.fvel; t_act = sj.action; t_c = sj.coins; t_lak = get_lak()
print(f"\nTarget JP[{R_END}]: c={t_c} act=0x{t_act:x} pos={t_pos} yaw={t_yaw} fv={t_fv:.4f} lak={t_lak}")

# STEP 1: Polish r=496..625 WITHOUT rng constraint starting from j=(511, 539, 558) -> see if dp -> 0.00u!
# Wait: better yet, try 20 different (j1, j2, j3) combos that ALREADY start close to JP[625], or lock j=(511,539,558) first!
pads = []
for r in range(496, R_END + 1):
    p = base_l22[r]
    b = p.button
    if 496 <= r <= 578:
        b = p.button & ~0x8000
        if r in (511, 539, 540, 558): b |= 0x8000
    pads.append([b, p.stick_x, p.stick_y])

def eval_lock(pads):
    jp_gen.copy_to(st496, g); sj.refresh_base()
    for b, sx, sy in pads:
        g.step_game(GamePad(b, sx, sy))
    dp = math.dist(sj.pos, t_pos)
    dy = abs(s16diff(sj.yaw, t_yaw))
    dfv = abs(sj.fvel - t_fv)
    dlak = abs(s16diff(get_lak(), t_lak))
    pen = 0.0
    if sj.action != t_act: pen += 5000.0
    if sj.coins < t_c: pen += 5000.0 * (t_c - sj.coins)
    return pen + dp + 0.08 * dy + 25.0 * dfv + 0.02 * dlak, dp, dy, dfv, dlak, sj.coins, get_rng(), sj.action == t_act

best = eval_lock(pads)
print(f"Init r=496..{R_END}: dp={best[1]:.2f} dy={best[2]} dfv={best[3]:.3f} c={best[5]} rng=0x{best[6]:04x} act={best[7]}")

N = len(pads)
for step in (64, 32, 16, 8, 4, 2, 1):
    for rnd in range(3):
        imp = False
        for i in range(N):
            for ch in (1, 2):
                orig = pads[i][ch]
                for d in (step, -step):
                    nv = max(-127, min(127, orig + d))
                    if nv == orig: continue
                    pads[i][ch] = nv
                    res = eval_lock(pads)
                    if res[0] < best[0] - 1e-6:
                        best = res; orig = nv; imp = True
                    else:
                        pads[i][ch] = orig
        if not imp: break
    print(f"  step={step:2d}: dp={best[1]:.5f} dy={best[2]} dfv={best[3]:.5f} dlak={best[4]} c={best[5]} rng=0x{best[6]:04x} act={best[7]}")

# Check if we got a clean lock AND test its full rollout!
jp_gen.copy_to(st496, g); sj.refresh_base()
for r in range(496, 1360):
    if r <= R_END:
        b, sx, sy = pads[r - 496]
        g.step_game(GamePad(b, sx, sy))
    else:
        g.step_game(base_l22[r])
    if r in (R_END, 642, 684, 708, 978, 1090, 1359):
        print(f"  FULL r={r:4d}: L{sj.level}A{sj.area} c={sj.coins:2d} mri2={get_obj_act(28)} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})")

# Now test: around this locked solution, if we slightly perturb early frames (r=500..555) and re-polish ONLY r=575..625 (or test rng sensitivity), how fast do we hit c642=37 & mri2=3?
json.dump({"r_start": 496, "r_end": R_END, "pads": pads, "dp": best[1], "dy": best[2], "dfv": best[3]}, open(f"{ROOT}/tools/old_star_opt/scout-4/v053_lock625_seed.json", "w"))
