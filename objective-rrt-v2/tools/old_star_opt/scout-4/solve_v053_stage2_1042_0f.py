import os, sys, math, ctypes, json, time, random
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p53 = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-1/v053_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)
lk = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_lock_r382_mri1_red2.json"))
pab = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_patch_a2b.json"))
JP_L22A1 = 94659; US_L22A1 = 66235

def s16diff(a, b):
    d = (a - b) & 0xffff
    return d - 65536 if d >= 32768 else d

base_l22 = []
for r in range(1360):
    if 264 <= r <= 382: base_l22.append(GamePad(*lk["pads"][r - 264]))
    elif 685 <= r <= 708: base_l22.append(GamePad(*pab["pads_b"][r - 685]))
    else: base_l22.append(pus[US_L22A1 + r])

START_S2 = 1013; TGT = 1042
jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_L22A1 + START_S2):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
st1013 = jp_gen.copy(g)
for r in range(START_S2, TGT + 1): g.step_game(base_l22[r])
st1043 = jp_gen.copy(g)
t_pos = sj.pos; t_yaw = sj.yaw; t_fv = sj.fvel; t_act = sj.action
t_lak = ctypes.c_int16.from_address(sj.base + jp_core.JP["gLakituState"] + 0x5c).value
c1042_base = sj.coins
print(f"Target JP[{TGT}]: pos={tuple(round(v,2) for v in t_pos)} yaw={t_yaw} fv={t_fv:.3f} c={c1042_base}")

# Fast oracle: given rng at r=1042 end (before r=1043), does base_l22[1043..1095] auto-grab +5 BC (c >= 75)?!
oracle_cache = {}
def check_rng1042(rng_val):
    if rng_val in oracle_cache: return oracle_cache[rng_val]
    jp_gen.copy_to(st1043, g); sj.refresh_base()
    ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = rng_val
    for r in range(1043, 1096): g.step_game(base_l22[r])
    ok = (sj.coins >= c1042_base + 5)
    oracle_cache[rng_val] = ok
    return ok

# Test ~600 short A-hop + stick-wiggle perturbations on r=1013..1042 (30 frames -> takes ~2 seconds!)
# AND check BOTH dp to t_pos AND oracle(rng1042)!
N = TGT - START_S2 + 1
orig_pads = [[base_l22[START_S2 + i].button, base_l22[START_S2 + i].stick_x, base_l22[START_S2 + i].stick_y] for i in range(N)]
py_rng = random.Random(123)
seen_rng = set(); winners = []
t0 = time.time()

# Systematic 1-hop and 2-hop + wiggle patterns on r=1013..1038
cands = []
# 1) single mini-hops (1-2f A) at ra=1013..1034 with optional small stick wiggle
for ra in range(1013, 1035):
    for dur in [1, 2]:
        cands.append(([(ra, dur)], []))
# 2) two mini-hops
for ra1 in range(1013, 1024):
    for ra2 in range(ra1 + 8, 1038):
        cands.append(([(ra1, 1), (ra2, 1)], []))
# 3) random small stick wiggles (staying on ground!) + 0..1 mini-hop
for _ in range(400):
    hops = [(py_rng.randint(1013, 1033), py_rng.randint(1, 2))] if py_rng.random() < 0.7 else []
    w = [(py_rng.randint(0, N - 1), py_rng.randint(-40, 40), py_rng.randint(-40, 40)) for _ in range(py_rng.randint(1, 4))]
    cands.append((hops, w))

for hops, wiggles in cands:
    pads = [list(x) for x in orig_pads]
    for ra, dur in hops:
        for r in range(ra, min(TGT + 1, ra + dur)):
            pads[r - START_S2][0] |= 0x8000
    for idx, dx, dy in wiggles:
        pads[idx][1] = max(-128, min(127, pads[idx][1] + dx))
        pads[idx][2] = max(-128, min(127, pads[idx][2] + dy))
    jp_gen.copy_to(st1013, g); sj.refresh_base()
    for b, sx, sy in pads: g.step_game(GamePad(b, sx, sy))
    rng1042 = ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value
    seen_rng.add(rng1042)
    if (sj.action & 0xfff) == 0x446 and check_rng1042(rng1042):
        dp = math.sqrt(sum((a-b)**2 for a,b in zip(sj.pos, t_pos)))
        winners.append((dp, rng1042, pads))

winners.sort(key=lambda x: x[0])
print(f"Tested {len(cands)} patterns in {time.time()-t0:.1f}s -> unique rng@1042={len(seen_rng)}, ORACLE WINNERS={len(winners)}!")
for w in winners[:5]:
    print(f"  winner dp1042={w[0]:.2f} rng={w[1]:#06x}")

# Take the closest oracle winner (if any!) and polish r=1013..1042 to lock JP[1042] AT 0.00u WHILE KEEPING c1095 >= 75!!
if winners:
    for wi, (dp0, r0, wpads) in enumerate(winners[:5]):
        pads = [list(x) for x in wpads]
        def eval_lock(pads):
            jp_gen.copy_to(st1013, g); sj.refresh_base()
            for b, sx, sy in pads: g.step_game(GamePad(b, sx, sy))
            p = sj.pos; yw = sj.yaw; fv = sj.fvel; act = sj.action
            lak = ctypes.c_int16.from_address(sj.base + jp_core.JP["gLakituState"] + 0x5c).value
            rng1042 = ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value
            ok_bc = check_rng1042(rng1042)
            dp = math.sqrt((p[0]-t_pos[0])**2 + (p[1]-t_pos[1])**2 + (p[2]-t_pos[2])**2)
            dy = abs(s16diff(yw, t_yaw))
            dfv = abs(fv - t_fv)
            dlak = abs(s16diff(lak, t_lak))
            act_pen = 0.0 if (act & 0xfff) == (t_act & 0xfff) else 5000.0
            bc_pen = 0.0 if ok_bc else 10000.0
            return dp + dy * 0.05 + dfv * 10.0 + dlak * 0.1 + act_pen + bc_pen, dp, dy, dfv, ok_bc
        best = eval_lock(pads)
        for step in [20, 10, 5, 2, 1]:
            for rnd in range(4):
                imp = False
                for idx in range(N):
                    for ci in (1, 2):
                        orig = pads[idx][ci]
                        for delta in (step, -step):
                            nv = max(-128, min(127, orig + delta))
                            if nv == orig: continue
                            pads[idx][ci] = nv
                            res = eval_lock(pads)
                            if res[0] < best[0] - 1e-6:
                                best = res; orig = nv; imp = True
                            else:
                                pads[idx][ci] = orig
                if not imp: break
        # Full replay to Volcano!
        jp_gen.copy_to(st1013, g); sj.refresh_base()
        for b, sx, sy in pads: g.step_game(GamePad(b, sx, sy))
        for r in range(1043, 1360): g.step_game(base_l22[r])
        print(f"  [winner #{wi}] locked dp={best[1]:.5f} dy={best[2]} dfv={best[3]:.5f} | Volcano: L{sj.level}A{sj.area} coins={sj.coins} pos={tuple(round(v,1) for v in sj.pos)}")
        if sj.level == 22 and sj.area == 2 and sj.coins >= 91:
            print(f"  *** BOOM!! +0f ZERO-EXTRA-FRAME 91-COIN VOLCANO ENTRY LOCKED!! ***")
            json.dump({"start_rel": START_S2, "tgt": TGT, "pads": pads, "dp": best[1], "coins_end": sj.coins},
                      open(f"{ROOT}/tools/old_star_opt/scout-4/v053_stage2_91c_0f.json", "w"))
            break
