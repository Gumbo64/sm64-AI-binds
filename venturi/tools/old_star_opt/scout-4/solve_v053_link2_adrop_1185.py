import os, sys, math, ctypes, json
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
def set_rng(v): ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = v
def get_obj_act(idx): return ctypes.c_int32.from_address(sj.base + jp_core.JP["gObjectPool"] + idx * 0x260 + 0x14c).value
def get_lak(): return ctypes.c_int16.from_address(sj.base + jp_core.JP["gLakituState"] + 0x5c).value

# 1) Quick check: why did v053_link1_215_dump.json miss 1 coin between 642 and 1090?
d215 = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_link1_215_dump.json"))
for i in range(JP_L22A1): g.step_game(p53[i])
st0 = jp_gen.copy(g)
c_base = {}
for r in range(1360):
    g.step_game(base_l22[r])
    if r == 1185: t1185 = (sj.pos, sj.yaw, sj.fvel, sj.action, sj.coins, get_lak())
    if r in (642, 684, 695, 708, 785, 885, 978, 1050, 1090): c_base[r] = sj.coins

jp_gen.copy_to(st0, g); sj.refresh_base()
c_215 = {}
for r in range(1091):
    p = GamePad(*d215["pads_189_382"][r - 189]) if 189 <= r <= 382 else base_l22[r]
    g.step_game(p)
    if r in c_base: c_215[r] = sj.coins
print("Coin comparison base vs 215_dump:")
for r in sorted(c_base):
    print(f"  r={r:4d}: base={c_base[r]:2d}  215={c_215[r]:2d}  diff={c_215[r]-c_base[r]:+d}")

# 2) LINK 2 SOLVER on off=-10 (rng0=0xc35c, c1050=71, mri2=3):
#    Apply known_adrop (drop A on r=1058, 1064, 1065) -> grabs Mr.I #2 +5 Blue Coin at r=1094 (c=76)!
#    Then lock JP[1185] (c=84 -> 92c Volcano!) at ex2 = +8, +9, +10, +11, +12f!
print(f"\nTarget JP[1185]: c={t1185[4]} act=0x{t1185[3]:x} pos=({t1185[0][0]:.2f},{t1185[0][1]:.2f},{t1185[0][2]:.2f}) yaw={t1185[1]} fv={t1185[2]:.3f}")
jp_gen.copy_to(st0, g); sj.refresh_base()
set_rng(0xc35c)
for r in range(1095):
    p = base_l22[r]
    if r in (1058, 1064, 1065): p = GamePad(p.button & ~0x8000, p.stick_x, p.stick_y)
    g.step_game(p)
st1095 = jp_gen.copy(g)
print(f"off=-10 after known_adrop at r=1094: c={sj.coins} act=0x{sj.action:x} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) yaw={sj.yaw} fv={sj.fvel:.2f}")

# Check base_l22 A-presses in r=1095..1185:
# Earlier: [1113..1119, 1137..1144, 1182..1185]
# With ex2 = +8..+12f, we have 91 + ex2 frames from r=1095 to target JP[1185]!
# Let's try jump timings (rh1, rh2, rh3) around (1119, 1145, 1182+ex2) and optimize stick to lock JP[1185] with c==84!
for ex2 in (8, 9, 10, 11, 12):
    N = 91 + ex2  # frames k=0..N-1 (r=1095..1185+ex2)
    # Build initial pads: shift 2nd hop to ~1119, 3rd hop to ~1145, island exit jump to last 4 frames (N-4..N-1)!
    pads = []
    for k in range(N):
        r_us = min(1185, 1095 + int(k * 90 / (N - 1)))
        p = base_l22[r_us]
        b = 0
        # Hop 1 across lava: k in [24..30] (r=1119..1125)
        # Hop 2 onto y=307 island: k in [50..57] (r=1145..1152)
        # Jump off y=307 island (same as JP[1182..1185]): k in [N-4..N-1]
        if (24 <= k <= 30) or (50 <= k <= 57) or (k >= N - 4):
            b = 0x8000
        pads.append([b, p.stick_x, p.stick_y])

    def eval1185(ps):
        jp_gen.copy_to(st1095, g); sj.refresh_base()
        for b, sx, sy in ps: g.step_game(GamePad(b, sx, sy))
        dp = math.dist(sj.pos, t1185[0])
        dy = abs(s16diff(sj.yaw, t1185[1]))
        dfv = abs(sj.fvel - t1185[2])
        dlak = abs(s16diff(get_lak(), t1185[5]))
        pen = 0.0
        if sj.action != t1185[3]: pen += 5000.0
        if sj.coins < 84: pen += 800.0 * (84 - sj.coins)
        return pen + dp + 0.1 * dy + 30.0 * dfv + 0.05 * dlak, dp, dy, dfv, sj.coins, sj.action == t1185[3]

    best = eval1185(pads)
    for step in (64, 32, 16, 8, 4, 2, 1):
        for _ in range(3):
            imp = False
            for i in range(N):
                for ch in (1, 2):
                    orig = pads[i][ch]
                    for d in (step, -step):
                        nv = max(-127, min(127, orig + d))
                        if nv == orig: continue
                        pads[i][ch] = nv
                        res = eval1185(pads)
                        if res[0] < best[0] - 1e-6: best = res; orig = nv; imp = True
                        else: pads[i][ch] = orig
            if not imp: break
    # Roll out to Volcano!
    jp_gen.copy_to(st1095, g); sj.refresh_base()
    for b, sx, sy in pads: g.step_game(GamePad(b, sx, sy))
    for r in range(1186, 1360): g.step_game(base_l22[r])
    print(f"  ex2=+{ex2:2d}f: dp={best[1]:.4f} dy={best[2]} dfv={best[3]:.4f} c1185={best[4]} act={best[5]} -> END L{sj.level}A{sj.area} c={sj.coins} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})")
    if sj.level == 22 and sj.area == 2 and sj.coins >= 92:
        out_path = f"{ROOT}/tools/old_star_opt/scout-4/v053_link2_adrop_1185.json"
        json.dump({"ex2": ex2, "r_start": 1095, "r_end_us": 1185, "pads": pads, "dp": best[1], "dy": best[2], "dfv": best[3], "c_volcano": sj.coins}, open(out_path, "w"))
        print(f"  *** JACKPOT LINK 2 BANKED AT ex2=+{ex2}f -> 92c VOLCANO!! SAVED {out_path}!! ***")
        break
