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

def get_obj_act(s, idx): return ctypes.c_int32.from_address(s.base + jp_core.JP["gObjectPool"] + idx * 0x260 + 0x14c).value
def get_obj_tmr(s, idx): return ctypes.c_int32.from_address(s.base + jp_core.JP["gObjectPool"] + idx * 0x260 + 0x154).value
def get_lak(s): return ctypes.c_int16.from_address(s.base + jp_core.JP["gLakituState"] + 0x5c).value

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)

for i in range(JP_L22A1): g.step_game(p53[i])
for r in range(725):
    g.step_game(base_l22[r])
    if r == 511: st512 = jp_gen.copy(g)
    elif r == 578: t578 = (sj.pos, sj.yaw, sj.fvel, sj.action, sj.coins, get_lak(sj))
    elif r == 722: c722_pos = sj.pos

# Reproduce tr=0 pads1 (step 8,4,2,1, 3 iters)
p = [list(x) for x in h1["pads1"]]
def eval1(pp):
    jp_gen.copy_to(st512, g); sj.refresh_base()
    for b, sx, sy in pp: g.step_game(GamePad(b, sx, sy))
    dp = math.dist(sj.pos, t578[0]); dy = abs(s16diff(sj.yaw, t578[1])); dfv = abs(sj.fvel - t578[2])
    dlak = abs(s16diff(get_lak(sj), t578[5]))
    pen = (5000.0 if (sj.action & 0xfff) != (t578[3] & 0xfff) else 0.0) + (500.0 * max(0, t578[4] - sj.coins))
    return dp + dy * 0.25 + dfv * 50.0 + dlak * 0.2 + pen, dp

b1 = eval1(p)
for step in (8, 4, 2, 1):
    for _ in range(3):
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

# Method 1: Sweep single/tiny tweaks to LAST 15 frames of p (r=564..578) OR r=709..725!
# Remember: on tr=0, dp=0.00938, c642=37, c785=45, mri2=3, c1095=75!
# Wait: what is Mario's action at r=709..740?
jp_gen.copy_to(st512, g); sj.refresh_base()
for b0, sx, sy in p: g.step_game(GamePad(b0, sx, sy))
for r in range(579, 985):
    g.step_game(base_l22[r])
    if r == 708: st709 = jp_gen.copy(g)
    if r in (718, 720, 722, 725, 728, 730, 735, 740, 745):
        print(f"  tr0 r={r}: act=0x{sj.action:x} c={sj.coins} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) d722={math.dist(sj.pos,c722_pos):.2f}")
    if r == 740: t740 = (sj.pos, sj.yaw, sj.fvel, sj.action, get_lak(sj))
    if r == 978: print(f"  tr0 r=978: mri2={get_obj_act(sj,28)} tmr={get_obj_tmr(sj,28)} c={sj.coins}")

# Method 1: Scan tiny tweaks on r=710..724 (+-1..8 stick) and check FULL replay to r=1095!
print("\nScanning tiny tweaks on r=709..724 -> locking t740 -> full check to r=1095:")
p709 = [[base_l22[r].button, base_l22[r].stick_x, base_l22[r].stick_y] for r in range(709, 741)]
def eval740(ps):
    jp_gen.copy_to(st709, g); sj.refresh_base()
    d722 = 1e9
    for idx, (b0, sx, sy) in enumerate(ps):
        g.step_game(GamePad(b0, sx, sy))
        r = 709 + idx
        if 719 <= r <= 725:
            d = math.dist(sj.pos, c722_pos)
            if d < d722: d722 = d
    dp = math.dist(sj.pos, t740[0]); dy = abs(s16diff(sj.yaw, t740[1])); dfv = abs(sj.fvel - t740[2])
    dlak = abs(s16diff(get_lak(sj), t740[4]))
    pen = (5000.0 if sj.action != t740[3] else 0.0)
    if sj.coins < 46: pen += 2000.0 * (46 - sj.coins) + 10.0 * d722
    return pen + 50.0 * dp + 5.0 * dy + 500.0 * dfv + 0.5 * dlak, dp, dy, dfv, sj.coins

b7 = eval740(p709)
for step in (4, 2, 1):
    for _ in range(6):
        imp = False
        for i in range(len(p709)):
            for ch in (1, 2):
                orig = p709[i][ch]
                for d in (step, -step):
                    nv = max(-128, min(127, orig + d))
                    if nv == orig: continue
                    p709[i][ch] = nv
                    res = eval740(p709)
                    if res[0] < b7[0] - 1e-7: b7 = res; orig = nv; imp = True
                    else: p709[i][ch] = orig
        if not imp: break
    print(f"  709..740 step={step}: c740={b7[4]} dp={b7[1]:.5f} dy={b7[2]} dfv={b7[3]:.5f}", flush=True)

# Full check!
jp_gen.copy_to(st709, g); sj.refresh_base()
for b0, sx, sy in p709: g.step_game(GamePad(b0, sx, sy))
c740 = sj.coins
for r in range(741, 1096):
    o = base_l22[r]
    if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
    g.step_game(o)
    if r == 978: mri2 = get_obj_act(sj, 28)
print(f"FULL CHECK Method 1: c740={c740} mri2={mri2} c1095={sj.coins} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) yaw={sj.yaw}")
if sj.coins == 76 and mri2 == 3:
    out = f"{ROOT}/tools/old_star_opt/scout-4/v053_REAL_HALF1_76c.json"
    json.dump({
        "extra_hub": 0, "pads1": p, "r709_end": 740, "pads709": p709,
        "st1096": {"pos": list(sj.pos), "yaw": sj.yaw, "fv": sj.fvel, "act": sj.action, "lak": get_lak(sj), "coins": sj.coins},
    }, open(out, "w"))
    print(f"*** BOOOOOOOM!! SAVED 100% REAL ZERO-RAM-EDIT HUB+0f 76-COIN HALF 1 -> {out}!! ***")
    sys.exit(0)

# Method 2: Check direct 1-frame tweaks on p (r=512..578) around tr=0!
print("\nMethod 2: Sweeping 1-frame +-1..4 tweaks on p[45..66] (keeping c642=37, getting c785=46 & mri2=3 & c1095=76):")
for idx in range(45, len(p)):
    for ch in (1, 2):
        for delta in (-4, -2, -1, 1, 2, 4):
            cand = [list(x) for x in p]
            nv = max(-128, min(127, cand[idx][ch] + delta))
            if nv == cand[idx][ch]: continue
            cand[idx][ch] = nv
            jp_gen.copy_to(st512, g); sj.refresh_base()
            for b0, sx, sy in cand: g.step_game(GamePad(b0, sx, sy))
            if math.dist(sj.pos, t578[0]) > 0.5: continue
            c642 = c785 = mri2 = 0
            for r in range(579, 1096):
                o = base_l22[r]
                if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
                g.step_game(o)
                if r == 642: c642 = sj.coins
                elif r == 785: c785 = sj.coins
                elif r == 978: mri2 = get_obj_act(sj, 28)
            if c642 == 37 and c785 == 46 and mri2 == 3 and sj.coins == 76:
                print(f"  *** HIT idx={idx} ch={ch} d={delta:+d}: c642={c642} c785={c785} mri2={mri2} c1095={sj.coins} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) yaw={sj.yaw} ***")
                out = f"{ROOT}/tools/old_star_opt/scout-4/v053_REAL_HALF1_76c.json"
                json.dump({
                    "extra_hub": 0, "pads1": cand, "r709_end": None, "pads709": None,
                    "st1096": {"pos": list(sj.pos), "yaw": sj.yaw, "fv": sj.fvel, "act": sj.action, "lak": get_lak(sj), "coins": sj.coins},
                }, open(out, "w"))
                print(f"*** BOOOOOOOM!! SAVED 100% REAL ZERO-RAM-EDIT HUB+0f 76-COIN HALF 1 -> {out}!! ***")
                sys.exit(0)
