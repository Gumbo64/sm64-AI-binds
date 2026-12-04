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

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)

def get_obj_act(idx): return ctypes.c_int32.from_address(sj.base + jp_core.JP["gObjectPool"] + idx * 0x260 + 0x14c).value
def get_obj_tmr(idx): return ctypes.c_int32.from_address(sj.base + jp_core.JP["gObjectPool"] + idx * 0x260 + 0x154).value
def get_obj_i32(idx, off): return ctypes.c_int32.from_address(sj.base + jp_core.JP["gObjectPool"] + idx * 0x260 + off).value
def get_lak(): return ctypes.c_int16.from_address(sj.base + jp_core.JP["gLakituState"] + 0x5c).value

# 1) Polish h1["pads1"] tightly (2s!) and inspect obj[28] at r_us = 925..995!
for i in range(JP_L22A1 + 579):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
    if i == JP_L22A1 + 511: st512 = jp_gen.copy(g)
t1_pos = sj.pos; t1_yaw = sj.yaw; t1_fv = sj.fvel; t1_act = sj.action; t1_c = sj.coins; t1_lak = get_lak()

pads1 = [list(x) for x in h1["pads1"]]
def eval1(pads):
    jp_gen.copy_to(st512, g); sj.refresh_base()
    for b, sx, sy in pads: g.step_game(GamePad(b, sx, sy))
    dp = math.dist(sj.pos, t1_pos); dy = abs(s16diff(sj.yaw, t1_yaw)); dfv = abs(sj.fvel - t1_fv); dlak = abs(s16diff(get_lak(), t1_lak))
    pen = (5000.0 if sj.action != t1_act else 0.0) + (5000.0 * max(0, t1_c - sj.coins))
    return pen + dp + 0.25 * dy + 50.0 * dfv + 0.05 * dlak, dp

best = eval1(pads1)
for step in (16, 8, 4, 2, 1):
    for _ in range(3):
        imp = False
        for i in range(len(pads1)):
            for ch in (1, 2):
                orig = pads1[i][ch]
                for d in (step, -step):
                    nv = max(-127, min(127, orig + d))
                    if nv == orig: continue
                    pads1[i][ch] = nv
                    res = eval1(pads1)
                    if res[0] < best[0] - 1e-6: best = res; orig = nv; imp = True
                    else: pads1[i][ch] = orig
        if not imp: break

print(f"=== POLISHED ex1=+2f (dp={best[1]:.5f}): Inspect obj[28] (Mr.I #2) at r_us=925..995 ===")
jp_gen.copy_to(st512, g); sj.refresh_base()
for b, sx, sy in pads1: g.step_game(GamePad(b, sx, sy))
for r in range(579, 995):
    g.step_game(base_l22[r])
    if r == 642: print(f"  r_us=642: c={sj.coins}")
    if r in (925, 930, 935, 938, 940, 942, 945, 950, 955, 960, 965, 970, 974, 978, 985):
        # Print oAction(0x14c), oTimer(0x154), oMrISpinAmount(0x104?), oMrISpinDirection(0x100?)
        f4 = get_obj_i32(28, 0xf4); f8 = get_obj_i32(28, 0xf8); fc = get_obj_i32(28, 0xfc); o100 = get_obj_i32(28, 0x100)
        print(f"  r_us={r:3d}: c={sj.coins} obj[28] act={get_obj_act(28)} tmr={get_obj_tmr(28):2d} f4={f4} f8={f8} fc={fc} 100={o100} mario=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})")

# Compare with base_l22 at r=925..985!
print("\n=== BASE (+0f) obj[28] at r=925..985 ===")
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_L22A1 + 986):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
    r = i - JP_L22A1
    if r in (925, 930, 935, 938, 940, 942, 945, 950, 955, 960, 965, 970, 974, 978, 985):
        f4 = get_obj_i32(28, 0xf4); f8 = get_obj_i32(28, 0xf8); fc = get_obj_i32(28, 0xfc); o100 = get_obj_i32(28, 0x100)
        print(f"  r_us={r:3d}: c={sj.coins} obj[28] act={get_obj_act(28)} tmr={get_obj_tmr(28):2d} f4={f4} f8={f8} fc={fc} 100={o100} mario=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})")
