import os, sys, math, ctypes, json, random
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
def get_gt(s): return ctypes.c_uint32.from_address(s.base + jp_core.JP["gGlobalTimer"]).value
def get_obj_act(s, idx): return ctypes.c_int32.from_address(s.base + jp_core.JP["gObjectPool"] + idx * 0x260 + 0x14c).value
def get_obj_tmr(s, idx): return ctypes.c_int32.from_address(s.base + jp_core.JP["gObjectPool"] + idx * 0x260 + 0x154).value
def get_lak(s): return ctypes.c_int16.from_address(s.base + jp_core.JP["gLakituState"] + 0x5c).value

# LFSR distance helper
def lfsr_step(r):
    if r == 0x560a: r = 0
    s0 = (r & 0xff) << 8; s0 = s0 ^ r
    r = ((s0 & 0xff) << 8) | ((s0 & 0xff00) >> 8)
    s0 = ((s0 & 0xff) << 1) ^ r
    s1 = (s0 >> 1) ^ 0xff80
    if (s0 & 1) == 0:
        r = 0 if s1 == 0xaa55 else (s1 ^ 0x1ff4)
    else:
        r = s1 ^ 0x8180
    return r & 0xffff

def lfsr_dist(a, b, maxd=500):
    x = a
    for k in range(maxd + 1):
        if x == b: return k
        x = lfsr_step(x)
    x = b
    for k in range(1, maxd + 1):
        if x == a: return -k
        x = lfsr_step(x)
    return None

print(f"dLFSR(0xb7ef -> 0xec51) = {lfsr_dist(0xb7ef, 0xec51)}")

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)

# Get exact reference t578 on base_l22 (gt=94660, extra_hub=0f!)
for i in range(JP_L22A1): g.step_game(p53[i])
for r in range(579):
    g.step_game(base_l22[r])
    if r == 511: st512_e0 = jp_gen.copy(g); rng512_e0 = get_rng(sj)
    elif r == 578: t578 = (sj.pos, sj.yaw, sj.fvel, sj.action, sj.coins, get_lak(sj))

print(f"CASE 0 (extra_hub=+0f, ZERO HUB CHANGES, gt=94660): rng512=0x{rng512_e0:04x}")

# Test 60 randomized tight pads1 trials on CASE 0 (extra_hub=+0f, gt=94660)!
# Notice how fast each trial is: only 67 frames polish + 517 frames replay!
def polish_and_test(st512, label, n_trials=40):
    rng = random.Random(42)
    hits = []
    def eval1(p):
        jp_gen.copy_to(st512, g); sj.refresh_base()
        for b, sx, sy in p: g.step_game(GamePad(b, sx, sy))
        dp = math.dist(sj.pos, t578[0]); dy = abs(s16diff(sj.yaw, t578[1])); dfv = abs(sj.fvel - t578[2])
        dlak = abs(s16diff(get_lak(sj), t578[5]))
        pen = (5000.0 if (sj.action & 0xfff) != (t578[3] & 0xfff) else 0.0) + (500.0 * max(0, t578[4] - sj.coins))
        return dp + dy * 0.25 + dfv * 50.0 + dlak * 0.2 + pen, dp, dy, dfv

    for tr in range(n_trials):
        p = [list(x) for x in h1["pads1"]]
        if tr > 0:
            # Perturb early frames slightly to vary dust/RNG at r=512..560
            for k in range(3):
                ii = rng.randrange(0, 40)
                ci = rng.choice((1, 2))
                p[ii][ci] = max(-128, min(127, p[ii][ci] + rng.choice((-12, -8, -4, 4, 8, 12))))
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
        if b1[1] > 0.03:
            continue
        # Replay r=579..1095 with known_adrop!
        jp_gen.copy_to(st512, g); sj.refresh_base()
        for b0, sx, sy in p: g.step_game(GamePad(b0, sx, sy))
        r580 = get_rng(sj)
        c642 = c785 = mri2_978 = c1095 = 0
        for r in range(579, 1096):
            o = base_l22[r]
            if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
            g.step_game(o)
            if r == 642: c642 = sj.coins
            elif r == 785: c785 = sj.coins
            elif r == 978: mri2_978 = get_obj_act(sj, 28)
        c1095 = sj.coins
        if (c642 >= 37 and mri2_978 == 3) or c1095 >= 75:
            print(f"  [{label}] tr={tr:2d} dp={b1[1]:.5f} rng580=0x{r580:04x} c642={c642} c785={c785} mri2={mri2_978} c1095={c1095} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) yaw={sj.yaw}", flush=True)
            if c642 == 37 and c785 == 46 and mri2_978 == 3 and c1095 == 76:
                hits.append((b1[1], p, r580, sj.pos, sj.yaw, sj.fvel, sj.action, get_lak(sj)))
                if len(hits) >= 2:
                    break
        elif tr < 8:
            print(f"  [{label}] tr={tr:2d} dp={b1[1]:.5f} rng580=0x{r580:04x} c642={c642} c785={c785} mri2={mri2_978} c1095={c1095}", flush=True)
    return hits

hits0 = polish_and_test(st512_e0, "HUB+0f", 50)
if hits0:
    dp, p, r580, pos, yaw, fv, act, lak = hits0[0]
    print(f"\n*** JACKPOT ON HUB+0f (ZERO HUB CHANGES!! +28f ROUTE!!): dp={dp:.5f} rng580=0x{r580:04x} pos={pos} yaw={yaw} ***")
    json.dump({"extra_hub": 0, "pads1": p, "rng580": r580, "st1096": {"pos": list(pos), "yaw": yaw, "fv": fv, "act": act, "lak": lak}},
              open(f"{ROOT}/tools/old_star_opt/scout-4/v053_REAL_HALF1_76c.json", "w"))
    sys.exit(0)

# Fallback: try different hub delays (n_ins = 1, 2, 3, 4) if HUB+0f didn't hit
print("\nTrying small L6A3 hub RNG shifts (n_ins=1,2,3,4)...")
g2 = jp_gen.create_game(); sj2 = jp_core.FastState(g2, jp_core.JP)
for i in range(94526): g2.step_game(p53[i])
st94526 = jp_gen.copy(g2)
for n_ins in (1, 2, 3, 4):
    jp_gen.copy_to(st94526, g2); sj2.refresh_base()
    seq_h = list(p53[94526:94529]) + [GamePad(0, -33, 70)] * n_ins + list(p53[94529:94545])
    hub_pads = None
    for k, pd in enumerate(seq_h):
        g2.step_game(pd)
        if sj2.action == 0x1300:
            hub_pads = seq_h[:k + 1] + list(p53[94538:JP_L22A1])
            break
    if not hub_pads: continue
    jp_gen.copy_to(st94526, g2); sj2.refresh_base()
    for pd in hub_pads: g2.step_game(pd)
    print(f"  n_ins={n_ins}: extra_hub={len(hub_pads)-(JP_L22A1-94526):+d}f gt={get_gt(sj2)} rng0=0x{get_rng(sj2):04x} dLFSR_vs_base={lfsr_dist(0xf4c4, get_rng(sj2))}")
