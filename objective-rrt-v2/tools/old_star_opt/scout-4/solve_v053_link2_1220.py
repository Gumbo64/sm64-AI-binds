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

# Get target JP[1220] (AFTER clearing the r=1210 ledge edge!)
for i in range(JP_L22A1 + 1221):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
    if i == JP_L22A1 + 1220:
        t1220 = (sj.pos, sj.yaw, sj.fvel, sj.action, get_lak(sj), sj.coins)
print(f"Target JP[1220]: c={t1220[5]} act=0x{t1220[3]:x} pos={tuple(round(v,2) for v in t1220[0])} yaw={t1220[1]} fv={t1220[2]:.4f}")

# Run off=-10 with known_adrop to r=1096 -> st1096
g2 = jp_gen.create_game(); sj2 = jp_core.FastState(g2, jp_core.JP)
for i in range(JP_L22A1): g2.step_game(p53[i])
ctypes.c_uint16.from_address(sj2.base + jp_core.JP["gRandomSeed16"]).value = 0xc35c
for r in range(1096):
    o = base_l22[r]
    if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
    g2.step_game(o)
st1096 = jp_gen.copy(g2)

# Append base_l22[1186..1220] to l2["pads"] and polish ONLY the last 45 frames (r_us=1175..1220)!
pads = [list(x) for x in l2["pads"]] + [[base_l22[r].button, base_l22[r].stick_x, base_l22[r].stick_y] for r in range(1186, 1221)]
N = len(pads)
# Checkpoint at N - 45!
jp_gen.copy_to(st1096, g2); sj2.refresh_base()
for b, sx, sy in pads[:N - 45]: g2.step_game(GamePad(b, sx, sy))
st_sub = jp_gen.copy(g2)
tail = pads[N - 45:]

def eval1220(t_ps):
    jp_gen.copy_to(st_sub, g2); sj2.refresh_base()
    for b, sx, sy in t_ps: g2.step_game(GamePad(b, sx, sy))
    dp = math.dist(sj2.pos, t1220[0]); dy = abs(s16diff(sj2.yaw, t1220[1])); dfv = abs(sj2.fvel - t1220[2])
    dlak = abs(s16diff(get_lak(sj2), t1220[4]))
    pen = (5000.0 if sj2.action != t1220[3] else 0.0) + (2000.0 * max(0, 84 - sj2.coins))
    return pen + dp + 0.1 * dy + 30.0 * dfv + 0.05 * dlak, dp, dy, dfv, dlak, sj2.coins, sj2.action == t1220[3]

best = eval1220(tail)
print(f"Init JP[1220]: dp={best[1]:.2f} dy={best[2]} dfv={best[3]:.3f} c={best[5]} act={best[6]}")
for step in (64, 32, 16, 8, 4, 2, 1):
    for _ in range(4):
        imp = False
        for i in range(len(tail)):
            for ch in (1, 2):
                orig = tail[i][ch]
                for d in (step, -step):
                    nv = max(-128, min(127, orig + d))
                    if nv == orig: continue
                    tail[i][ch] = nv
                    res = eval1220(tail)
                    if res[0] < best[0] - 1e-6: best = res; orig = nv; imp = True
                    else: tail[i][ch] = orig
        if not imp: break
    print(f"  step={step:2d}: dp={best[1]:.5f} dy={best[2]} dfv={best[3]:.5f} dlak={best[4]} c={best[5]} act={best[6]}")

full_l2 = pads[:N - 45] + tail

# Roll out to Volcano on BOTH off=-10 (expect 92c!) AND base_l22 (expect 91c!)
for label, rng_inj in [("base_l22 (expect 91c)", None), ("off=-10 (expect 92c!!)", 0xc35c)]:
    g3 = jp_gen.create_game(); sj3 = jp_core.FastState(g3, jp_core.JP)
    for i in range(JP_L22A1): g3.step_game(p53[i])
    if rng_inj is not None:
        ctypes.c_uint16.from_address(sj3.base + jp_core.JP["gRandomSeed16"]).value = rng_inj
    for r in range(1096):
        o = base_l22[r]
        if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
        g3.step_game(o)
    for b, sx, sy in full_l2: g3.step_game(GamePad(b, sx, sy))
    for r in range(1221, 1360): g3.step_game(base_l22[r])
    print(f"  ROLLOUT {label}: L{sj3.level}A{sj3.area} coins={sj3.coins} pos=({sj3.pos[0]:.1f},{sj3.pos[1]:.1f},{sj3.pos[2]:.1f})")

if sj3.level == 22 and sj3.area == 2 and sj3.coins >= 92:
    out_path = f"{ROOT}/tools/old_star_opt/scout-4/v053_link2_e10_92c_VOLCANO.json"
    json.dump({"ex2": 10, "r_start": 1096, "r_end_us": 1220, "pads": full_l2, "dp": best[1], "dy": best[2], "dfv": best[3], "c_volcano_m10": sj3.coins}, open(out_path, "w"))
    print(f"\n*** BOOM!! LINK 2 100% SOLVED -> 92 COINS INTO L22A2 VOLCANO AT ex2=+10f!! SAVED {out_path}!! ***")
