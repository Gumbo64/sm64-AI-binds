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

# === PART 1: Fast oracle on r=980..1086 -> JP[1086] (y=154.0, fv=61.7, flat platform!!) ===
# Notice: Mr.I #2's Blue Coin spawns at r=1079 (BEFORE r=1086!), so we simply simulate r=980..1095 directly OR check bc@1092!
START_S2 = 980; TGT = 1086
jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_L22A1 + START_S2):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
st980 = jp_gen.copy(g)
for r in range(START_S2, TGT + 1): g.step_game(base_l22[r])
t_pos = sj.pos; t_yaw = sj.yaw; t_fv = sj.fvel; t_act = sj.action
t_lak = ctypes.c_int16.from_address(sj.base + jp_core.JP["gLakituState"] + 0x5c).value
c1086_base = sj.coins
print(f"Target JP[{TGT}]: pos={tuple(round(v,2) for v in t_pos)} yaw={t_yaw} fv={t_fv:.3f} act={t_act:#x} c={c1086_base}")

N = TGT - START_S2 + 1
orig_pads = [[base_l22[START_S2 + i].button, base_l22[START_S2 + i].stick_x, base_l22[START_S2 + i].stick_y] for i in range(N)]
jlist = [(982,983), (1000,1000), (1043,1043), (1058,1065)]
py_rng = random.Random(314)

cands = []
# Single & pair jump shifts + mini-hops on r=1013..1040 (flat bridge!)
for s, e in jlist:
    for ds in [-2, -1, 0, 1, 2]:
        for de in [-2, -1, 0, 1, 2]:
            if ds == 0 and de == 0: continue
            if e + de >= s + ds: cands.append(([("shift", s, e, s+ds, e+de)], []))
for ra in range(1013, 1038):
    for dur in [1, 2]: cands.append(([("add", ra, dur)], []))
for _ in range(1000):
    ops = []
    if py_rng.random() < 0.7:
        s, e = py_rng.choice(jlist)
        ds = py_rng.choice([-2, -1, 0, 1, 2]); de = py_rng.choice([-1, 0, 1, 2])
        if e + de >= s + ds: ops.append(("shift", s, e, s+ds, e+de))
    if py_rng.random() < 0.7:
        ops.append(("add", py_rng.randint(1013, 1038), py_rng.choice([1, 2])))
    w = [(py_rng.randint(0, N - 10), py_rng.randint(-20, 20), py_rng.randint(-20, 20)) for _ in range(py_rng.randint(0, 3))]
    cands.append((ops, w))

seen = set(); bc_winners = []
t0 = time.time()
for ops, wiggles in cands:
    pads = [list(x) for x in orig_pads]
    for op in ops:
        if op[0] == "add":
            _, ra, dur = op
            for r in range(ra, min(TGT + 1, ra + dur)): pads[r - START_S2][0] |= 0x8000
        else:
            _, os_, oe_, ns_, ne_ = op
            for r in range(os_, oe_ + 1):
                if START_S2 <= r <= TGT: pads[r - START_S2][0] &= ~0x8000
            for r in range(ns_, ne_ + 1):
                if START_S2 <= r <= TGT: pads[r - START_S2][0] |= 0x8000
    for idx, dx, dy in wiggles:
        pads[idx][1] = max(-128, min(127, pads[idx][1] + dx))
        pads[idx][2] = max(-128, min(127, pads[idx][2] + dy))
    jp_gen.copy_to(st980, g); sj.refresh_base()
    for b, sx, sy in pads: g.step_game(GamePad(b, sx, sy))
    rng1086 = ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value
    seen.add(rng1086)
    p = sj.pos; dp = math.sqrt(sum((a-b)**2 for a,b in zip(p, t_pos)))
    if sj.coins >= c1086_base and dp < 180.0:
        # Check where Mr.I #2's Blue Coin is at r=1092 by stepping 9 US frames (1087..1095)!
        # Wait: even better, check bc88's dist to US's r=1092 pos (6518.2, 359.8+80, -2863.4)!!
        for r in range(1087, 1096): g.step_game(base_l22[r])
        if sj.coins >= c1086_base + 5:
            bc_winners.append((dp, sj.coins, rng1086, ops, pads))
        else:
            # Also check if bc is within 160u of US[1092] (meaning once dp1086->0, it'll grab it!)
            pool = sj.base + jp_core.JP["gObjectPool"]
            for i in range(240):
                bo = pool + i * 0x260
                if not ctypes.c_uint16.from_address(bo + 0x74).value: continue
                if not (ctypes.c_uint32.from_address(bo + 0x130).value & 0x10): continue
                ox = ctypes.c_float.from_address(bo + 0xa0).value
                oy = ctypes.c_float.from_address(bo + 0xa4).value
                oz = ctypes.c_float.from_address(bo + 0xa8).value
                if abs(ox - 6518) < 160 and abs(oz + 2863) < 160 and 280 <= oy <= 520:
                    bc_winners.append((dp + 10.0, sj.coins, rng1086, ops, pads))
                    break

bc_winners.sort(key=lambda x: x[0])
print(f"Tested {len(cands)} late patterns in {time.time()-t0:.1f}s -> unique rng@1086={len(seen)} | BC WINNERS={len(bc_winners)}!")
for w in bc_winners[:8]:
    print(f"  bc_winner: dp1086={w[0]:.1f} c1095={w[1]} rng={w[2]:#06x} ops={w[3]}")

# Polish top BC winners to lock JP[1086] AT 0.00u AND verify full Volcano replay (91c at +0f!!)!
for wi, (dp0, c0, r0, ops0, wpads) in enumerate(bc_winners[:5]):
    pads = [list(x) for x in wpads]
    def eval_s2(pads):
        jp_gen.copy_to(st980, g); sj.refresh_base()
        for b, sx, sy in pads: g.step_game(GamePad(b, sx, sy))
        p = sj.pos; yw = sj.yaw; fv = sj.fvel; act = sj.action; co = sj.coins
        lak = ctypes.c_int16.from_address(sj.base + jp_core.JP["gLakituState"] + 0x5c).value
        # Step 9 frames to verify +5 BC grab!
        for r in range(1087, 1096): g.step_game(base_l22[r])
        got_bc = (sj.coins >= c1086_base + 5)
        dp = math.sqrt((p[0]-t_pos[0])**2 + (p[1]-t_pos[1])**2 + (p[2]-t_pos[2])**2)
        dy = abs(s16diff(yw, t_yaw))
        dfv = abs(fv - t_fv)
        dlak = abs(s16diff(lak, t_lak))
        act_pen = 0.0 if (act & 0xfff) == (t_act & 0xfff) else 5000.0
        c_pen = 0.0 if co >= c1086_base else 500.0 * (c1086_base - co)
        bc_pen = 0.0 if got_bc else 10000.0
        return dp + dy * 0.05 + dfv * 10.0 + dlak * 0.1 + act_pen + c_pen + bc_pen, dp, dy, dfv, got_bc
    best = eval_s2(pads)
    for step in [15, 7, 3, 1]:
        for rnd in range(4):
            imp = False
            for idx in range(N):
                for ci in (1, 2):
                    orig = pads[idx][ci]
                    for delta in (step, -step):
                        nv = max(-128, min(127, orig + delta))
                        if nv == orig: continue
                        pads[idx][ci] = nv
                        res = eval_s2(pads)
                        if res[0] < best[0] - 1e-6:
                            best = res; orig = nv; imp = True
                        else:
                            pads[idx][ci] = orig
            if not imp: break
    jp_gen.copy_to(st980, g); sj.refresh_base()
    for b, sx, sy in pads: g.step_game(GamePad(b, sx, sy))
    for r in range(1087, 1360): g.step_game(base_l22[r])
    print(f"  [S2 #{wi}] locked dp1086={best[1]:.5f} dy={best[2]} dfv={best[3]:.5f} got_bc={best[4]} | Volcano: L{sj.level}A{sj.area} coins={sj.coins}")
    if sj.level == 22 and sj.area == 2 and sj.coins >= 91:
        print(f"  *** BOOM!! +0f 91-COIN VOLCANO ENTRY LOCKED!! ***")
        json.dump({"start_rel": START_S2, "tgt": TGT, "pads": pads, "dp": best[1], "coins_end": sj.coins},
                  open(f"{ROOT}/tools/old_star_opt/scout-4/v053_s2_91c_0f.json", "w"))
        break
