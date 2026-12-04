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

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_L22A1 + 264): g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
st264 = jp_gen.copy(g)
for r in range(264, 383): g.step_game(base_l22[r])
st383 = jp_gen.copy(g)
t_pos = sj.pos; t_yaw = sj.yaw; t_fv = sj.fvel; t_act = sj.action; t_c = sj.coins
t_lak = ctypes.c_int16.from_address(sj.base + jp_core.JP["gLakituState"] + 0x5c).value
print(f"Target JP[382]: pos={tuple(round(v,2) for v in t_pos)} yaw={t_yaw} fv={t_fv:.3f} c={t_c}")

# Fast 3-stage oracle at r=382 end: given rng@382 (assuming mri1 died on same frame r=338!),
# does base_l22[383..1359] hit >= 92 COINS (code=2) or 87c+mri2==3 (code=1)?!
oracle_cache = {}
def check_rng382(rng_val):
    if rng_val in oracle_cache: return oracle_cache[rng_val]
    jp_gen.copy_to(st383, g); sj.refresh_base()
    ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = rng_val
    for r in range(383, 496): g.step_game(base_l22[r])
    if sj.coins < 29:
        oracle_cache[rng_val] = (0, sj.coins); return (0, sj.coins)
    for r in range(496, 643): g.step_game(base_l22[r])
    if sj.coins < 37:
        oracle_cache[rng_val] = (0, sj.coins); return (0, sj.coins)
    mri2 = 0
    for r in range(643, 1360):
        g.step_game(base_l22[r])
        if r == 978:
            o28 = sj.base + jp_core.JP["gObjectPool"] + 28 * 0x260
            mri2 = ctypes.c_int32.from_address(o28 + 0x14c).value
    if sj.level == 22 and sj.area == 2 and sj.coins >= 92:
        res = (2, sj.coins)
    elif sj.level == 22 and sj.area == 2 and sj.coins >= 87 and mri2 == 3:
        res = (1, sj.coins)
    else:
        res = (0, sj.coins)
    oracle_cache[rng_val] = res
    return res

# Sample 2,000 tiny perturbations of lk["pads"] (r=264..382) keeping mri1==3 and dp382 < 120u!
# Notice: adding a 1-frame A-hop on flat ground r=290..330 or r=366..375, or shifting jump r=277/r=337 by ±1f, or stick wiggles!
orig_pads = [list(x) for x in lk["pads"]]
N = len(orig_pads) # 119
# Find existing A-frames in lk["pads"]
a_idx = [i for i, p in enumerate(orig_pads) if (p[0] & 0x8000)]
print("Existing A-frames in r=264..382:", [264 + i for i in a_idx])

py_rng = random.Random(2026)
seen_rng = set(); w2 = []; w1 = []
t0 = time.time()

for trial in range(2500):
    pads = [list(x) for x in orig_pads]
    mode = trial % 4
    if mode == 0:
        # 1-frame A mini-hop on flat ground (r=292..325 or r=366..376) + small stick tweak
        ra = py_rng.choice(list(range(292, 326)) + list(range(366, 377)))
        pads[ra - 264][0] |= 0x8000
        if py_rng.random() < 0.4 and ra + 1 < 382: pads[ra + 1 - 264][0] |= 0x8000
    elif mode == 1:
        # Shift/resize jump 337..345 by ±1..2f + small stick tweak
        if py_rng.random() < 0.5: pads[337 - 264][0] &= ~0x8000
        if py_rng.random() < 0.5: pads[336 - 264][0] |= 0x8000
        if py_rng.random() < 0.5: pads[344 - 264][0] ^= 0x8000
        if py_rng.random() < 0.5: pads[345 - 264][0] ^= 0x8000
    elif mode == 2:
        # 2-5 small stick perturbations on r=286..376
        for _ in range(py_rng.randint(2, 5)):
            idx = py_rng.randint(22, N - 6)
            pads[idx][1] = max(-128, min(127, pads[idx][1] + py_rng.randint(-30, 30)))
            pads[idx][2] = max(-128, min(127, pads[idx][2] + py_rng.randint(-30, 30)))
    else:
        # Combined mini-hop + stick perturbation
        ra = py_rng.choice(list(range(292, 326)) + list(range(366, 376)))
        pads[ra - 264][0] |= 0x8000
        for _ in range(py_rng.randint(1, 3)):
            idx = py_rng.randint(22, N - 6)
            pads[idx][1] = max(-128, min(127, pads[idx][1] + py_rng.randint(-20, 20)))
            pads[idx][2] = max(-128, min(127, pads[idx][2] + py_rng.randint(-20, 20)))

    jp_gen.copy_to(st264, g); sj.refresh_base()
    mri1_dead = False
    for k, (b, sx, sy) in enumerate(pads):
        g.step_game(GamePad(b, sx, sy))
        if k == 77: # r=341
            o69 = sj.base + jp_core.JP["gObjectPool"] + 69 * 0x260
            mri1_dead = (ctypes.c_int32.from_address(o69 + 0x14c).value == 3)
            if not mri1_dead: break
    if not mri1_dead: continue
    if (sj.action & 0xfff) != 0x446 or abs(sj.pos[1] - 152.0) > 5.0: continue
    dp = math.hypot(sj.pos[0] - t_pos[0], sj.pos[2] - t_pos[2])
    if dp > 150.0: continue
    rng382 = ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value
    if rng382 in seen_rng: continue
    seen_rng.add(rng382)
    code, c_end = check_rng382(rng382)
    if code == 2:
        print(f"  *** DIRECT +0f 92c ORACLE JACKPOT!! trial={trial} dp382={dp:.1f} c382={sj.coins} rng={rng382:#06x} ***")
        w2.append((dp, rng382, pads))
        if len(w2) >= 4: break
    elif code == 1:
        w1.append((dp, rng382, pads))

w2.sort(key=lambda x: x[0]); w1.sort(key=lambda x: x[0])
print(f"Done in {time.time()-t0:.1f}s -> unique rng@382={len(seen_rng)} | DIRECT 92c={len(w2)}, 87c+mri2={len(w1)}")

# Polish top winners (prioritize DIRECT 92c, else closest 87c+mri2!) to lock JP[382] at dp < 0.02u, dy = 0, dfv = 0.00000!!
pool_w = [(2, x) for x in w2[:3]] + [(1, x) for x in w1[:3]]
for target_code, (dp0, r0, wpads) in pool_w:
    pads = [list(x) for x in wpads]
    # Remember: only optimize indices 60..118 (r=324..382) so Mr.I #1 stays dead on exact same frame!
    # Wait: check BOTH oracle AND full replay at the end!
    def eval_l(pads):
        jp_gen.copy_to(st264, g); sj.refresh_base()
        mri_ok = False; d_red2 = 9999.0
        for k, (b, sx, sy) in enumerate(pads):
            g.step_game(GamePad(b, sx, sy))
            r = 264 + k
            if r == 341:
                o69 = sj.base + jp_core.JP["gObjectPool"] + 69 * 0x260
                mri_ok = (ctypes.c_int32.from_address(o69 + 0x14c).value == 3)
            if 374 <= r <= 378:
                d = math.hypot(sj.pos[0] + 5100.0, sj.pos[2] - 1750.0)
                if d < d_red2: d_red2 = d
        p = sj.pos; yw = sj.yaw; fv = sj.fvel; act = sj.action; co = sj.coins
        lak = ctypes.c_int16.from_address(sj.base + jp_core.JP["gLakituState"] + 0x5c).value
        rng382 = ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value
        code, _ = check_rng382(rng382)
        dp = math.sqrt((p[0]-t_pos[0])**2 + (p[1]-t_pos[1])**2 + (p[2]-t_pos[2])**2)
        dy = abs(s16diff(yw, t_yaw))
        dfv = abs(fv - t_fv)
        dlak = abs(s16diff(lak, t_lak))
        act_pen = 0.0 if (act & 0xfff) == (t_act & 0xfff) else 5000.0
        mri_pen = 0.0 if mri_ok else 4000.0
        red_pen = 0.0 if co >= 9 else (2.0 * max(0.0, d_red2 - 134.0) + 20.0)
        rng_pen = 0.0 if code >= target_code else 10000.0
        return dp + dy * 0.05 + dfv * 10.0 + dlak * 0.1 + act_pen + mri_pen + red_pen + rng_pen, dp, dy, dfv, co, code
    best = eval_l(pads)
    for step in [20, 10, 5, 2, 1]:
        for rnd in range(4):
            imp = False
            for idx in range(56, N):
                for ci in (1, 2):
                    orig = pads[idx][ci]
                    for delta in (step, -step):
                        nv = max(-128, min(127, orig + delta))
                        if nv == orig: continue
                        pads[idx][ci] = nv
                        res = eval_l(pads)
                        if res[0] < best[0] - 1e-6:
                            best = res; orig = nv; imp = True
                        else: pads[idx][ci] = orig
            if not imp: break
    # Full replay to Volcano!
    jp_gen.copy_to(st264, g); sj.refresh_base()
    for b, sx, sy in pads: g.step_game(GamePad(b, sx, sy))
    for r in range(383, 1360): g.step_game(base_l22[r])
    print(f"  [code={target_code} dp0={dp0:.1f}] locked dp382={best[1]:.5f} dy={best[2]} dfv={best[3]:.5f} c382={best[4]} | VOLCANO: L{sj.level}A{sj.area} coins={sj.coins} pos={tuple(round(v,1) for v in sj.pos)}")
    if sj.level == 22 and sj.area == 2 and sj.coins >= 92:
        print(f"  *** UNBELIEVABLE!! +0f ZERO-EXTRA-FRAME 92-COIN VOLCANO ENTRY LOCKED!! ***")
        json.dump({"start_rel": 264, "tgt": 382, "pads": pads, "dp": best[1], "coins_end": sj.coins},
                  open(f"{ROOT}/tools/old_star_opt/scout-4/v053_0f_92c_WINNER.json", "w"))
        break
    elif sj.level == 22 and sj.area == 2 and sj.coins >= 87:
        json.dump({"start_rel": 264, "tgt": 382, "pads": pads, "dp": best[1], "coins_end": sj.coins},
                  open(f"{ROOT}/tools/old_star_opt/scout-4/v053_0f_87c_mri2.json", "w"))
