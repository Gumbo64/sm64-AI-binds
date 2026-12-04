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

# Get exact coin positions at r=1038 & r=1054 on ref!
jp_gen.copy_to(st512, g); sj.refresh_base()
for b0, sx, sy in p: g.step_game(GamePad(b0, sx, sy))
for r in range(579, 1058):
    g.step_game(base_l22[r])
    if r == 884: st885 = jp_gen.copy(g)
    elif r == 1038: c1038_pos = sj.pos
    elif r == 1054: c1054_pos = sj.pos
print(f"Target missed coins: r1038={tuple(round(v,1) for v in c1038_pos)}, r1054={tuple(round(v,1) for v in c1054_pos)}")

# Run OOTB delay+1f to r=1024 (c=69, mri2=3 DEAD!) -> checkpoint st1025 and target t1057_ootb (where r=1058..1095 grabs +5 Blue Coin!)
ootb_ins = GamePad(0, base_l22[885].stick_x, base_l22[885].stick_y)
jp_gen.copy_to(st885, g); sj.refresh_base()
g.step_game(ootb_ins)
for r in range(885, 1096):
    o = base_l22[r]
    if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
    g.step_game(o)
    if r == 1024: st1025 = jp_gen.copy(g); c1024 = sj.coins
    elif r == 1057: t1057 = (sj.pos, sj.yaw, sj.fvel, sj.action, get_lak(sj))
    elif r == 1038: print(f"  OOTB at r=1038: d1038={math.dist(sj.pos, c1038_pos):.1f} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})")
    elif r == 1054: print(f"  OOTB at r=1054: d1054={math.dist(sj.pos, c1054_pos):.1f} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})")
print(f"OOTB st1025: c1024={c1024}, end c1095={sj.coins}")

# Polish r=1025..1057 (33 frames!) to grab BOTH c1038 & c1054 (c1057==71) AND lock t1057 (so r=1058..1095 grabs +5 Blue Coin -> c1095==76!!)!
ps1025 = [[base_l22[r].button, base_l22[r].stick_x, base_l22[r].stick_y] for r in range(1025, 1058)]
def eval1057(pps):
    jp_gen.copy_to(st1025, g); sj.refresh_base()
    d38 = 1e9; d54 = 1e9
    for idx, (bb, sx, sy) in enumerate(pps):
        g.step_game(GamePad(bb, sx, sy))
        r = 1025 + idx
        if 1033 <= r <= 1043:
            d = math.dist(sj.pos, c1038_pos)
            if d < d38: d38 = d
        if 1049 <= r <= 1057:
            d = math.dist(sj.pos, c1054_pos)
            if d < d54: d54 = d
    dp = math.dist(sj.pos, t1057[0]); dy = abs(s16diff(sj.yaw, t1057[1])); dfv = abs(sj.fvel - t1057[2])
    dlak = abs(s16diff(get_lak(sj), t1057[4]))
    pen = (5000.0 if sj.action != t1057[3] else 0.0)
    if sj.coins < 71: pen += 2000.0 * (71 - sj.coins) + 5.0 * (d38 + d54)
    return pen + dp + 0.2 * dy + 20.0 * dfv + 0.05 * dlak, dp, dy, dfv, sj.coins, d38, d54

b = eval1057(ps1025)
print(f"Init 1025..1057: c1057={b[4]} d38={b[5]:.1f} d54={b[6]:.1f} dp={b[1]:.2f}")
for step in (64, 32, 16, 8, 4, 2, 1):
    for _ in range(4):
        imp = False
        for i in range(len(ps1025)):
            for ch in (1, 2):
                orig = ps1025[i][ch]
                for d in (step, -step):
                    nv = max(-128, min(127, orig + d))
                    if nv == orig: continue
                    ps1025[i][ch] = nv
                    res = eval1057(ps1025)
                    if res[0] < b[0] - 1e-7: b = res; orig = nv; imp = True
                    else: ps1025[i][ch] = orig
        if not imp: break
    print(f"  step={step:2d}: c1057={b[4]} dp1057={b[1]:.5f} dy={b[2]} dfv={b[3]:.5f} d38={b[5]:.1f} d54={b[6]:.1f}", flush=True)

# Full check r=1058..1095 (known_adrop)!
jp_gen.copy_to(st1025, g); sj.refresh_base()
for bb, sx, sy in ps1025: g.step_game(GamePad(bb, sx, sy))
for r in range(1058, 1096):
    o = base_l22[r]
    if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
    g.step_game(o)
print(f"\nFULL CHECK HUB+0f +1f@885 + p1025..1057: c1095={sj.coins} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) yaw={sj.yaw} fv={sj.fvel:.2f} act=0x{sj.action:x}")
if sj.coins >= 76:
    out = f"{ROOT}/tools/old_star_opt/scout-4/v053_REAL_HALF1_76c.json"
    json.dump({
        "extra_hub": 0, "extra_885": 1, "ins_885": [0, base_l22[885].stick_x, base_l22[885].stick_y],
        "pads1": p, "r1025_end": 1057, "pads_1025": ps1025,
        "st1096": {"pos": list(sj.pos), "yaw": sj.yaw, "fv": sj.fvel, "act": sj.action, "lak": get_lak(sj), "coins": sj.coins},
    }, open(out, "w"))
    print(f"\n*** BOOOOOOOOOOOOOOOOOM!! 100% REAL ZERO-RAM-EDIT HUB+0f +1f@885 -> {sj.coins}-COIN HALF 1!! SAVED {out}!! ***")
