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

# Lock onto JP[578] (solid ground, fv=64.0 — NO fv=69.2 air-chain constraint!!)
START_S1 = 495; TGT = 578
jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_L22A1 + START_S1):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
st495 = jp_gen.copy(g)
for r in range(START_S1, TGT + 1): g.step_game(base_l22[r])
st579 = jp_gen.copy(g)
t_pos = sj.pos; t_yaw = sj.yaw; t_fv = sj.fvel; t_act = sj.action
t_lak = ctypes.c_int16.from_address(sj.base + jp_core.JP["gLakituState"] + 0x5c).value
c578_base = sj.coins
print(f"Target JP[{TGT}]: pos={tuple(round(v,2) for v in t_pos)} yaw={t_yaw} fv={t_fv:.3f} act={t_act:#x} c={c578_base}")

oracle_cache = {}
def check_rng578(rng_val):
    if rng_val in oracle_cache: return oracle_cache[rng_val]
    jp_gen.copy_to(st579, g); sj.refresh_base()
    ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = rng_val
    for r in range(TGT + 1, 643): g.step_game(base_l22[r])
    if sj.coins < 37:
        oracle_cache[rng_val] = (0, 0)
        return (0, 0)
    mri2 = 0
    for r in range(643, 1096):
        g.step_game(base_l22[r])
        if r == 978:
            o28 = sj.base + jp_core.JP["gObjectPool"] + 28 * 0x260
            mri2 = ctypes.c_int32.from_address(o28 + 0x14c).value
    res = (2, sj.coins) if sj.coins >= 76 else ((1, sj.coins) if mri2 == 3 else (0, sj.coins))
    oracle_cache[rng_val] = res
    return res

N = TGT - START_S1 + 1
orig_pads = [[base_l22[START_S1 + i].button, base_l22[START_S1 + i].stick_x, base_l22[START_S1 + i].stick_y] for i in range(N)]
jlist = [(515,515), (536,537), (556,556)]
py_rng = random.Random(2026)

cands = []
# 1) mini-hops on flat y=307 r=496..512 (keeps r=556..578 on ground to zero dfv!)
for ra in range(496, 513):
    for dur in [1, 2]: cands.append(([("add", ra, dur)], []))
# 2) jump shifts on 515, 536, 556
for s, e in jlist:
    for ds in [-2, -1, 0, 1, 2]:
        for de in [-1, 0, 1, 2]:
            if ds == 0 and de == 0: continue
            if e + de >= s + ds: cands.append(([("shift", s, e, s+ds, e+de)], []))
# 3) random combos of hops/shifts + small stick tweaks on r=496..570
for _ in range(900):
    ops = []
    if py_rng.random() < 0.65:
        s, e = py_rng.choice(jlist)
        d = py_rng.choice([-2, -1, 1, 2])
        ops.append(("shift", s, e, s + d, e + d))
    if py_rng.random() < 0.65:
        ra = py_rng.choice(list(range(496, 513)) + list(range(551, 555)) + list(range(566, 574)))
        ops.append(("add", ra, py_rng.choice([1, 2])))
    w = [(py_rng.randint(0, N - 8), py_rng.randint(-25, 25), py_rng.randint(-25, 25)) for _ in range(py_rng.randint(0, 3))]
    cands.append((ops, w))

seen = set(); winners_2 = []; winners_1 = []
t0 = time.time()
for ops, wiggles in cands:
    pads = [list(x) for x in orig_pads]
    for op in ops:
        if op[0] == "add":
            _, ra, dur = op
            for r in range(ra, min(TGT + 1, ra + dur)): pads[r - START_S1][0] |= 0x8000
        else:
            _, os_, oe_, ns_, ne_ = op
            for r in range(os_, oe_ + 1):
                if START_S1 <= r <= TGT: pads[r - START_S1][0] &= ~0x8000
            for r in range(ns_, ne_ + 1):
                if START_S1 <= r <= TGT: pads[r - START_S1][0] |= 0x8000
    for idx, dx, dy in wiggles:
        pads[idx][1] = max(-128, min(127, pads[idx][1] + dx))
        pads[idx][2] = max(-128, min(127, pads[idx][2] + dy))
    jp_gen.copy_to(st495, g); sj.refresh_base()
    for b, sx, sy in pads: g.step_game(GamePad(b, sx, sy))
    rng578 = ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value
    seen.add(rng578)
    if sj.coins >= c578_base and (sj.action & 0xfff) == 0x446:
        dp = math.sqrt(sum((a-b)**2 for a,b in zip(sj.pos, t_pos)))
        if dp < 180.0:
            code, c1095 = check_rng578(rng578)
            if code == 2: winners_2.append((dp, rng578, ops, pads))
            elif code == 1: winners_1.append((dp, rng578, ops, pads))

winners_2.sort(key=lambda x: x[0]); winners_1.sort(key=lambda x: x[0])
print(f"Tested {len(cands)} patterns in {time.time()-t0:.1f}s -> unique rng@578={len(seen)} | DIRECT 92c={len(winners_2)}, 87c+mri2={len(winners_1)}")
for w in winners_2[:3]: print(f"  *** DIRECT 92c WINNER!! dp578={w[0]:.1f} rng={w[1]:#06x} ops={w[2]} ***")
for w in winners_1[:5]: print(f"  87c+mri2 winner: dp578={w[0]:.1f} rng={w[1]:#06x} ops={w[2]}")

pool_w = [(2, x) for x in winners_2[:3]] + [(1, x) for x in winners_1[:5]]
for target_code, (dp0, r0, ops0, wpads) in pool_w:
    pads = [list(x) for x in wpads]
    def eval_lock(pads):
        jp_gen.copy_to(st495, g); sj.refresh_base()
        for b, sx, sy in pads: g.step_game(GamePad(b, sx, sy))
        p = sj.pos; yw = sj.yaw; fv = sj.fvel; act = sj.action; co = sj.coins
        lak = ctypes.c_int16.from_address(sj.base + jp_core.JP["gLakituState"] + 0x5c).value
        rng578 = ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value
        code, _ = check_rng578(rng578)
        dp = math.sqrt((p[0]-t_pos[0])**2 + (p[1]-t_pos[1])**2 + (p[2]-t_pos[2])**2)
        dy = abs(s16diff(yw, t_yaw))
        dfv = abs(fv - t_fv)
        dlak = abs(s16diff(lak, t_lak))
        act_pen = 0.0 if (act & 0xfff) == (t_act & 0xfff) else 5000.0
        c_pen = 0.0 if co >= c578_base else 500.0 * (c578_base - co)
        rng_pen = 0.0 if code >= target_code else 10000.0
        return dp + dy * 0.05 + dfv * 10.0 + dlak * 0.1 + act_pen + c_pen + rng_pen, dp, dy, dfv, co, code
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
    jp_gen.copy_to(st495, g); sj.refresh_base()
    for b, sx, sy in pads: g.step_game(GamePad(b, sx, sy))
    mri2 = 0
    for r in range(TGT + 1, 1360):
        g.step_game(base_l22[r])
        if r == 978:
            o28 = sj.base + jp_core.JP["gObjectPool"] + 28 * 0x260
            mri2 = ctypes.c_int32.from_address(o28 + 0x14c).value
    print(f"  [code={target_code} ops={ops0}] locked dp578={best[1]:.5f} dy={best[2]} dfv={best[3]:.5f} | Volcano: L{sj.level}A{sj.area} coins={sj.coins} mri2={mri2} pos={tuple(round(v,1) for v in sj.pos)}")
    if sj.level == 22 and sj.area == 2 and sj.coins >= 92:
        print(f"  *** JACKPOT!! DIRECT +0f 92-COIN VOLCANO ENTRY LOCKED!! ***")
        json.dump({"start_rel": START_S1, "tgt": TGT, "pads": pads, "dp": best[1], "coins_end": sj.coins},
                  open(f"{ROOT}/tools/old_star_opt/scout-4/v053_direct_92c_0f.json", "w"))
        break
    if sj.level == 22 and sj.area == 2 and sj.coins >= 87 and mri2 == 3:
        print(f"  *** BANKED +0f 87-COIN + DEAD MR.I #2 VOLCANO ENTRY!! ***")
        json.dump({"start_rel": START_S1, "tgt": TGT, "pads": pads, "dp": best[1], "coins_end": sj.coins},
                  open(f"{ROOT}/tools/old_star_opt/scout-4/v053_stage1_87c_mri2_0f.json", "w"))
        if target_code == 1: break
