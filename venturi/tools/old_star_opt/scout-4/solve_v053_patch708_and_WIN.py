import os, sys, math, ctypes, json
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p53 = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-1/v053_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)
lk = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_lock_r382_mri1_red2.json"))
pab = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_patch_a2b.json"))
l1 = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_link1_e2_tight.json"))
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

def get_rng(): return ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value
def get_obj_act(idx): return ctypes.c_int32.from_address(sj.base + jp_core.JP["gObjectPool"] + idx * 0x260 + 0x14c).value
def get_lak(): return ctypes.c_int16.from_address(sj.base + jp_core.JP["gLakituState"] + 0x5c).value

# 1) Record base_l22 coin pickups in r=709..785 and exact target JP[785] (and JP[800] flat ground if better!)
coins_709 = []; prev_c = 0
for i in range(JP_L22A1 + 801):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
    r = i - JP_L22A1
    if 709 <= r <= 785 and sj.coins > prev_c:
        coins_709.append((r, sj.pos))
    if r == 785: t785 = (sj.pos, sj.yaw, sj.fvel, sj.action, get_lak(), sj.coins)
    prev_c = sj.coins
print(f"Target JP[785]: c={t785[5]} pos={tuple(round(v,2) for v in t785[0])} yaw={t785[1]} fv={t785[2]:.4f}; {len(coins_709)} coins in 709..785:")
for r, p in coins_709: print(f"  r={r}: ({p[0]:.1f},{p[1]:.1f},{p[2]:.1f})")

# 2) Run up to r_us=708 with l1["pads1"] -> st708!
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_L22A1): g.step_game(p53[i])
for r in range(512): g.step_game(base_l22[r])
for b, sx, sy in l1["pads1"]: g.step_game(GamePad(b, sx, sy))
for r in range(579, 709): g.step_game(base_l22[r])
st708 = jp_gen.copy(g)
print(f"\nl1 at r_us=708: c={sj.coins} pos=({sj.pos[0]:.2f},{sj.pos[1]:.2f},{sj.pos[2]:.2f}) fv={sj.fvel:.4f} rng=0x{get_rng():04x}")

# Check which coin in 709..785 was missed!
prev_c = sj.coins
for r in range(709, 786):
    g.step_game(base_l22[r])
    if sj.coins > prev_c: print(f"  l1 got r={r}: {prev_c}->{sj.coins} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})")
    prev_c = sj.coins

# 3) Polish r_us=709..785 (77 frames!) to grab ALL 5 coins (c785 == 46!) AND lock JP[785] (dp < 0.002u, dy=0, dfv=0.00000)!
pads_709 = [[base_l22[r].button, base_l22[r].stick_x, base_l22[r].stick_y] for r in range(709, 786)]

def eval785(ps):
    jp_gen.copy_to(st708, g); sj.refresh_base()
    min_ds = [1e9] * len(coins_709)
    for b, sx, sy in ps:
        g.step_game(GamePad(b, sx, sy))
        mp = sj.pos
        for ci, (_, cp) in enumerate(coins_709):
            d = math.dist(mp, cp)
            if d < min_ds[ci]: min_ds[ci] = d
    dp = math.dist(sj.pos, t785[0]); dy = abs(s16diff(sj.yaw, t785[1])); dfv = abs(sj.fvel - t785[2])
    dlak = abs(s16diff(get_lak(), t785[4]))
    pen = (5000.0 if sj.action != t785[3] else 0.0)
    if sj.coins < 46:
        pen += 1500.0 * (46 - sj.coins) + sum(min_ds) * 4.0
    return pen + 5.0 * dp + 0.5 * dy + 50.0 * dfv + 0.1 * dlak, dp, dy, dfv, dlak, sj.coins, sj.action == t785[3]

b = eval785(pads_709)
print(f"\nInit 709..785: dp={b[1]:.4f} dy={b[2]} dfv={b[3]:.4f} c={b[5]} act={b[6]}")
for step in (32, 16, 8, 4, 2, 1):
    for _ in range(4):
        imp = False
        for i in range(len(pads_709)):
            for ch in (1, 2):
                orig = pads_709[i][ch]
                for d in (step, -step):
                    nv = max(-128, min(127, orig + d))
                    if nv == orig: continue
                    pads_709[i][ch] = nv
                    res = eval785(pads_709)
                    if res[0] < b[0] - 1e-6: b = res; orig = nv; imp = True
                    else: pads_709[i][ch] = orig
        if not imp: break
    print(f"  step={step:2d}: dp={b[1]:.5f} dy={b[2]} dfv={b[3]:.5f} dlak={b[4]} c={b[5]} act={b[6]}")

# 4) Roll out FULL END-TO-END: L6A3 -> L22A1 (with l1 + pads_709 + known_adrop + l2v) -> L22A2 (p53[96391:96988]) -> L6A3 58★!!
jp_gen.copy_to(st708, g); sj.refresh_base()
for b0, sx, sy in pads_709: g.step_game(GamePad(b0, sx, sy))
for r in range(786, 1096):
    o = base_l22[r]
    if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
    g.step_game(o)
    if r in (885, 978, 1050, 1090, 1095):
        print(f"  ROLL r_us={r:4d}: c={sj.coins:2d} mri2={get_obj_act(28)} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) yaw={sj.yaw} fv={sj.fvel:.2f}")
for b0, sx, sy in l2v["pads"]: g.step_game(GamePad(b0, sx, sy))
print(f"  VOLCANO ENTRY: L{sj.level}A{sj.area} coins={sj.coins} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})")

if sj.level == 22 and sj.area == 2 and sj.coins >= 92:
    # Play L22A2 verbatim p53[96391:96988]!
    max_c = sj.coins
    for f_v in range(96391, 96988):
        g.step_game(p53[f_v])
        if sj.coins > max_c: max_c = sj.coins
    lll_mask = ctypes.c_uint8.from_address(sj.base + jp_core.JP["gSaveBuffer"] + 0x0b + 7).value
    print(f"  *** FULL L22A2 FINISH!! L{sj.level}A{sj.area} stars={sj.stars} max_c={max_c} LLL=0x{lll_mask:02x} act=0x{sj.action:x} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) ***")
    json.dump({"r_start": 709, "r_end": 785, "pads": pads_709, "dp": b[1], "dy": b[2], "dfv": b[3]}, open(f"{ROOT}/tools/old_star_opt/scout-4/v053_patch_709_785.json", "w"))
