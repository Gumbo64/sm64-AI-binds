import os, sys, math, ctypes, json
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p53 = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-1/v053_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)
lk = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_lock_r382_mri1_red2.json"))
pab = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_patch_a2b.json"))
l2 = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_link2_e10_1185.json"))
JP_L22A1 = 94659; US_L22A1 = 66235

def s16diff(a, b):
    d = (a - b) & 0xffff
    return d - 65536 if d >= 32768 else d

base_l22 = []
for r in range(1360):
    if 264 <= r <= 382: base_l22.append(GamePad(*lk["pads"][r - 264]))
    elif 685 <= r <= 708: base_l22.append(GamePad(*pab["pads_b"][r - 685]))
    else: base_l22.append(pus[US_L22A1 + r])

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)

def get_lak(s): return ctypes.c_int16.from_address(s.base + jp_core.JP["gLakituState"] + 0x5c).value

# Get target JP[1220] and JP[1315] (right before jumping into Volcano at r=1316..1335!)
for i in range(JP_L22A1 + 1316):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
    r = i - JP_L22A1
    if r == 1220: t1220 = (sj.pos, sj.yaw, sj.fvel, sj.action, get_lak(sj), sj.coins)
    elif r == 1315: t1315 = (sj.pos, sj.yaw, sj.fvel, sj.action, get_lak(sj), sj.coins)
print(f"Target JP[1315]: c={t1315[5]} act=0x{t1315[3]:x} pos={tuple(round(v,2) for v in t1315[0])} yaw={t1315[1]} fv={t1315[2]:.4f}")

# Run off=-10 with known_adrop to r=1096 -> st1096
g2 = jp_gen.create_game(); sj2 = jp_core.FastState(g2, jp_core.JP)
for i in range(JP_L22A1): g2.step_game(p53[i])
ctypes.c_uint16.from_address(sj2.base + jp_core.JP["gRandomSeed16"]).value = 0xc35c
for r in range(1096):
    o = base_l22[r]
    if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
    g2.step_game(o)
st1096 = jp_gen.copy(g2)

# Step A: Reproduce the dp=14.41u lock at JP[1220] (takes 5s!)
pads_to_1220 = [list(x) for x in l2["pads"]] + [[base_l22[r].button, base_l22[r].stick_x, base_l22[r].stick_y] for r in range(1186, 1221)]
N1 = len(pads_to_1220)
jp_gen.copy_to(st1096, g2); sj2.refresh_base()
for b, sx, sy in pads_to_1220[:N1 - 45]: g2.step_game(GamePad(b, sx, sy))
st_sub1 = jp_gen.copy(g2)
tail1 = pads_to_1220[N1 - 45:]

def eval1220(t_ps):
    jp_gen.copy_to(st_sub1, g2); sj2.refresh_base()
    for b, sx, sy in t_ps: g2.step_game(GamePad(b, sx, sy))
    dp = math.dist(sj2.pos, t1220[0]); dy = abs(s16diff(sj2.yaw, t1220[1])); dfv = abs(sj2.fvel - t1220[2])
    pen = (5000.0 if sj2.action != t1220[3] else 0.0) + (2000.0 * max(0, 84 - sj2.coins))
    return pen + dp + 0.1 * dy + 30.0 * dfv, dp

b1 = eval1220(tail1)
for step in (64, 32, 16, 8, 4, 2, 1):
    for _ in range(2):
        imp = False
        for i in range(len(tail1)):
            for ch in (1, 2):
                orig = tail1[i][ch]
                for d in (step, -step):
                    nv = max(-128, min(127, orig + d))
                    if nv == orig: continue
                    tail1[i][ch] = nv
                    res = eval1220(tail1)
                    if res[0] < b1[0] - 1e-6: b1 = res; orig = nv; imp = True
                    else: tail1[i][ch] = orig
        if not imp: break
pads_1220 = pads_to_1220[:N1 - 45] + tail1
print(f"Step A JP[1220]: dp={b1[1]:.3f}")

# Step B: Now append base_l22[1221..1315] (95 frames!) and polish ONLY those 95 frames to lock JP[1315] with c==92!!
jp_gen.copy_to(st1096, g2); sj2.refresh_base()
for b, sx, sy in pads_1220: g2.step_game(GamePad(b, sx, sy))
st1220 = jp_gen.copy(g2)
tail2 = [[base_l22[r].button, base_l22[r].stick_x, base_l22[r].stick_y] for r in range(1221, 1316)]

def eval1315(t_ps):
    jp_gen.copy_to(st1220, g2); sj2.refresh_base()
    for b, sx, sy in t_ps: g2.step_game(GamePad(b, sx, sy))
    dp = math.dist(sj2.pos, t1315[0]); dy = abs(s16diff(sj2.yaw, t1315[1])); dfv = abs(sj2.fvel - t1315[2])
    dlak = abs(s16diff(get_lak(sj2), t1315[4]))
    pen = (5000.0 if sj2.action != t1315[3] else 0.0) + (1500.0 * max(0, 92 - sj2.coins))
    return pen + dp + 0.1 * dy + 30.0 * dfv + 0.05 * dlak, dp, dy, dfv, dlak, sj2.coins, sj2.action == t1315[3]

b2 = eval1315(tail2)
print(f"Step B init JP[1315]: dp={b2[1]:.2f} dy={b2[2]} dfv={b2[3]:.3f} c={b2[5]} act={b2[6]}")
for step in (64, 32, 16, 8, 4, 2, 1):
    for _ in range(3):
        imp = False
        for i in range(len(tail2)):
            for ch in (1, 2):
                orig = tail2[i][ch]
                for d in (step, -step):
                    nv = max(-128, min(127, orig + d))
                    if nv == orig: continue
                    tail2[i][ch] = nv
                    res = eval1315(tail2)
                    if res[0] < b2[0] - 1e-6: b2 = res; orig = nv; imp = True
                    else: tail2[i][ch] = orig
        if not imp: break
    print(f"  step={step:2d}: dp={b2[1]:.5f} dy={b2[2]} dfv={b2[3]:.5f} dlak={b2[4]} c={b2[5]} act={b2[6]}")

full_l2 = pads_1220 + tail2

# Roll out to Volcano on BOTH base_l22 (91c) AND off=-10 (92c!!) AND off=-6 AND off=+3!
for label, rng_inj in [("base_l22 (expect 91c)", None), ("off=-10 (expect 92c!!)", 0xc35c), ("off=-6 (expect 92c!!)", 0x16ab), ("off=+3 (expect 92c!!)", 0x1a77)]:
    g3 = jp_gen.create_game(); sj3 = jp_core.FastState(g3, jp_core.JP)
    for i in range(JP_L22A1): g3.step_game(p53[i])
    if rng_inj is not None:
        ctypes.c_uint16.from_address(sj3.base + jp_core.JP["gRandomSeed16"]).value = rng_inj
    for r in range(1096):
        o = base_l22[r]
        if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
        g3.step_game(o)
    for b, sx, sy in full_l2: g3.step_game(GamePad(b, sx, sy))
    for r in range(1316, 1360): g3.step_game(base_l22[r])
    print(f"  ROLLOUT {label}: L{sj3.level}A{sj3.area} coins={sj3.coins} pos=({sj3.pos[0]:.1f},{sj3.pos[1]:.1f},{sj3.pos[2]:.1f})")

if sj3.level == 22 and sj3.area == 2 and sj3.coins >= 92:
    out_path = f"{ROOT}/tools/old_star_opt/scout-4/v053_link2_e10_92c_VOLCANO.json"
    json.dump({"ex2": 10, "r_start": 1096, "r_end_us": 1315, "pads": full_l2, "dp1315": b2[1], "dy1315": b2[2], "dfv1315": b2[3], "c_volcano": sj3.coins}, open(out_path, "w"))
    print(f"\n*** BOOM!! LINK 2 100% SOLVED -> 92 COINS INTO L22A2 VOLCANO AT ex2=+10f!! SAVED {out_path}!! ***")
