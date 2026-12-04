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

def lfsr_step(r):
    if r == 0x560a: r = 0
    s0 = (r & 0xff) << 8; s0 = s0 ^ r
    r = ((s0 & 0xff) << 8) | ((s0 & 0xff00) >> 8)
    s0 = ((s0 & 0xff) << 1) ^ r
    s1 = (s0 >> 1) ^ 0xff80
    if (s0 & 1) == 0: r = 0 if s1 == 0xaa55 else (s1 ^ 0x1ff4)
    else: r = s1 ^ 0x8180
    return r & 0xffff

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)

for i in range(JP_L22A1): g.step_game(p53[i])
for r in range(579):
    g.step_game(base_l22[r])
    if r == 511: st512 = jp_gen.copy(g)
    elif r == 578: t578 = (sj.pos, sj.yaw, sj.fvel, sj.action, sj.coins, get_lak(sj))

# Build TIGHT pads1 (dp=0.00439, c642=37, c785=46!)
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

# Run to r=785 and save st786 (c=46!), also print Mario actions in 786..960
jp_gen.copy_to(st512, g); sj.refresh_base()
for b0, sx, sy in p: g.step_game(GamePad(b0, sx, sy))
for r in range(579, 786): g.step_game(base_l22[r])
st786 = jp_gen.copy(g); rng786 = get_rng(sj); c785 = sj.coins
print(f"At r=785: c={c785} rng786=0x{rng786:04x}")

# 1) Check how many LFSR steps forward from rng786 kill Mr. I #2 & give c1095==76!
cur = rng786
wins = []
for k in range(1, 50):
    cur = lfsr_step(cur)
    jp_gen.copy_to(st786, g); sj.refresh_base()
    ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = cur
    for r in range(786, 1096):
        o = base_l22[r]
        if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
        g.step_game(o)
        if r == 978: m2 = get_obj_act(sj, 28)
    if m2 == 3 and sj.coins == 76:
        wins.append(k)
print(f"Winning LFSR offsets +k at r=786 (mri2==3 & c1095==76): {wins[:20]} (total {len(wins)}/49!!)")

# 2) REAL ZERO-RAM-EDIT scan: check C-button / camera / stick / single-frame tweaks in r=786..950 (or r=0..150) that shift RNG & give c1095==76!
# First try harmless C-buttons / L / R / tiny +-1..3 stick tweaks on single frames r=786..950!
print("\nScanning REAL 1-frame tweaks in r=786..965 on HUB+0f TIGHT pads1 (ZERO RAM EDITS, +0f!):")
for r_t in range(786, 965):
    o0 = base_l22[r_t]
    cands = []
    # Try tiny stick tweaks (+-2, +-5, +-10)
    for dx, dy in ((4, 0), (-4, 0), (0, 4), (0, -4), (10, 0), (-10, 0), (0, 10), (0, -10)):
        cands.append(GamePad(o0.button, max(-128, min(127, o0.stick_x + dx)), max(-128, min(127, o0.stick_y + dy))))
    # Try C-left/right/up/down or R toggle (camera moves? wait: if camera moves, careful!)
    for pad_t in cands:
        jp_gen.copy_to(st786, g); sj.refresh_base()
        for r in range(786, 1096):
            o = pad_t if r == r_t else base_l22[r]
            if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
            g.step_game(o)
            if r == 978: m2 = get_obj_act(sj, 28)
        if m2 == 3 and sj.coins == 76:
            print(f"*** INSTANT ZERO-FRAME-COST JACKPOT!! r_t={r_t} pad=({pad_t.button},{pad_t.stick_x},{pad_t.stick_y}) -> mri2=3 c1095=76 pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) yaw={sj.yaw} fv={sj.fvel:.2f} act=0x{sj.action:x} ***")
            out = f"{ROOT}/tools/old_star_opt/scout-4/v053_REAL_HALF1_76c.json"
            json.dump({
                "extra_hub": 0, "pads1": p, "single_tweak": [r_t, [pad_t.button, pad_t.stick_x, pad_t.stick_y]],
                "st1096": {"pos": list(sj.pos), "yaw": sj.yaw, "fv": sj.fvel, "act": sj.action, "lak": get_lak(sj), "coins": sj.coins},
            }, open(out, "w"))
            print(f"SAVED {out}!!")
            sys.exit(0)
print("No single-frame tweak in 786..965 hit 76c; checking r=579..785 single-frame tweaks...")
jp_gen.copy_to(st512, g); sj.refresh_base()
for b0, sx, sy in p: g.step_game(GamePad(b0, sx, sy))
st579 = jp_gen.copy(g)
for r_t in range(579, 786):
    o0 = base_l22[r_t]
    for dx, dy in ((4, 0), (-4, 0), (0, 4), (0, -4)):
        pad_t = GamePad(o0.button, max(-128, min(127, o0.stick_x + dx)), max(-128, min(127, o0.stick_y + dy)))
        jp_gen.copy_to(st579, g); sj.refresh_base()
        c642 = c785 = m2 = 0
        for r in range(579, 1096):
            o = pad_t if r == r_t else base_l22[r]
            if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
            g.step_game(o)
            if r == 642: c642 = sj.coins
            elif r == 785: c785 = sj.coins
            elif r == 978: m2 = get_obj_act(sj, 28)
        if m2 == 3 and sj.coins == 76:
            print(f"*** INSTANT ZERO-FRAME-COST JACKPOT!! r_t={r_t} pad=({pad_t.button},{pad_t.stick_x},{pad_t.stick_y}) -> c642={c642} c785={c785} mri2=3 c1095=76 pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) yaw={sj.yaw} ***")
            out = f"{ROOT}/tools/old_star_opt/scout-4/v053_REAL_HALF1_76c.json"
            json.dump({
                "extra_hub": 0, "pads1": p, "single_tweak": [r_t, [pad_t.button, pad_t.stick_x, pad_t.stick_y]],
                "st1096": {"pos": list(sj.pos), "yaw": sj.yaw, "fv": sj.fvel, "act": sj.action, "lak": get_lak(sj), "coins": sj.coins},
            }, open(out, "w"))
            print(f"SAVED {out}!!")
            sys.exit(0)
print("Done scan.")
