import os, sys, math, ctypes, json, random
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
V053_BASE = f"{ROOT}/runs/old_star_opt/scout-1/v053_opt.m64"
_, p53 = jp_core.load_m64(V053_BASE)
_, pus = jp_core.load_m64(jp_core.US_M64)

JP_L22A1 = 94659; US_L22A1 = 66235

us_gen = SM64GameGenerator.from_file(jp_core.US_ROM)
gu = us_gen.create_game(); su = jp_core.FastState(gu, jp_core.US)
for i in range(US_L22A1): gu.step_game(pus[i])
us_tr = {}
for rel in range(375):
    gu.step_game(pus[US_L22A1 + rel])
    if 270 <= rel <= 372:
        us_tr[rel] = (su.pos, su.fvel, su.yaw, su.action, su.coins, su.lakitu_yaw)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_L22A1): g.step_game(p53[i])
for rel in range(270): g.step_game(pus[US_L22A1 + rel])
st270 = jp_gen.copy(g)

# Exact proven jrel=278 wall clear -> st286 (fv=59.47, on y=307)
pads_270_286 = []
for rel in range(270, 286):
    orig = pus[US_L22A1 + rel]
    btn = orig.button
    if 275 <= rel <= 284:
        btn = (btn & ~0x8000) | (0x8000 if 278 <= rel < 283 else 0)
    pads_270_286.append([btn, orig.stick_x, orig.stick_y])
    g.step_game(GamePad(btn, orig.stick_x, orig.stick_y))
st286 = jp_gen.copy(g)

def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

TGT = 370
tp, tfv, tyaw, tact, tc, tlak = us_tr[TGT]

def run_dyaw_solve(extra=4):
    # Control vector: dyaw[i] for i in 0..N-1 (steering relative to current sj.yaw!)
    # Jump on i = n_island (length 5f of 0x8000).
    N = (TGT - 286 + 1) + extra # 85 + extra
    n_island = 51 + extra       # jump at i = n_island -> lands around N - 6!
    dyaws = [0] * N
    # Seed dyaws by pure-pursuit toward US trajectory!
    jp_gen.copy_to(st286, g); sj.refresh_base()
    for i in range(N):
        if i < n_island:
            u_idx = min(336, int(round(286 + (i + 3) * 50.0 / max(1, n_island))))
            up = us_tr[u_idx][0]
            ang = int(round(math.atan2(up[0] - sj.pos[0], up[2] - sj.pos[2]) * 32768.0 / math.pi))
            d = ((ang - sj.yaw + 32768) % 65536) - 32768
            d = max(-2048, min(2048, d))
        elif i < n_island + 28:
            # In air: hold forward (d=0) to maximize fv!
            d = 0
        else:
            # On y=152 landing (final 6 frames): match US[365..370] yaw turn!
            u_idx = min(370, 337 + (i - n_island))
            ang = us_tr[u_idx][2]
            d = ((ang - sj.yaw + 32768) % 65536) - 32768
            d = max(-2048, min(2048, d))
        dyaws[i] = d
        sx, sy = stick_for_yaw(sj.yaw + d, sj.lakitu_yaw)
        btn = 0x8000 if (n_island <= i < n_island + 5) else 0
        g.step_game(GamePad(btn, sx, sy))

    def eval_dy(dv, j_idx):
        jp_gen.copy_to(st286, g); sj.refresh_base()
        pads = []
        bad = 0.0
        for i, d in enumerate(dv):
            sx, sy = stick_for_yaw(sj.yaw + d, sj.lakitu_yaw)
            btn = 0x8000 if (j_idx <= i < j_idx + 5) else 0
            g.step_game(GamePad(btn, sx, sy))
            pads.append([btn, sx, sy])
            if i == j_idx - 1 and sj.pos[1] < 290: bad += 500.0
        p = sj.pos
        dp = math.hypot(p[0]-tp[0], p[2]-tp[2])
        dy_h = abs(p[1] - tp[1])
        dyaw_e = abs(((sj.yaw - tyaw + 32768) % 65536) - 32768)
        dlak = abs(((sj.lakitu_yaw - tlak + 32768) % 65536) - 32768)
        dfv = abs(sj.fvel - tfv)
        c_pen = 400.0 if sj.coins < tc else 0.0
        a_pen = 500.0 if sj.action != tact else 0.0
        loss = dp + 10.0*dy_h + 0.08*dyaw_e + 0.03*dlak + 40.0*dfv + c_pen + a_pen + bad
        return loss, dp, dyaw_e, dlak, dfv, sj.coins, sj.action, pads

    best_j = n_island
    best_dv = list(dyaws)
    best_r = eval_dy(best_dv, best_j)
    # Try j_idx offsets +-3 first
    for dj in (-3, -2, -1, 1, 2, 3):
        r = eval_dy(best_dv, n_island + dj)
        if r[0] < best_r[0]:
            best_r = r; best_j = n_island + dj
    print(f"\n=== dyaw-solver extra=+{extra}f (j={best_j}): init loss={best_r[0]:.2f} dp={best_r[1]:.1f} dyaw={best_r[2]} dlak={best_r[3]} dfv={best_r[4]:.2f} c={best_r[5]} ===")

    # Smooth coordinate descent + block perturbations in dyaw space!
    # Active ground frames: 0..best_j-1 (on y=307) and best_j+26..N-1 (on y=152)!
    active_idx = list(range(0, best_j)) + list(range(max(best_j + 24, N - 10), N))
    rng = random.Random(7 + extra)
    for step_sz in (800, 350, 150, 60, 25, 10, 4, 2, 1):
        # 2 passes of randomized coordinate + pair-compensation descent at each scale!
        for _pass in range(3):
            improved = False
            order = list(active_idx)
            rng.shuffle(order)
            for idx in order:
                for delta in (step_sz, -step_sz):
                    nv = max(-2048, min(2048, best_dv[idx] + delta))
                    if nv == best_dv[idx]: continue
                    cand = list(best_dv); cand[idx] = nv
                    r = eval_dy(cand, best_j)
                    if r[0] < best_r[0] - 1e-6:
                        best_r = r; best_dv = cand; improved = True
                        break
            # Also try compensating pairs (idx1 += delta, idx2 -= delta) to shift (x,z) with ZERO yaw change!!
            for _p in range(30):
                i1, i2 = rng.sample(active_idx, 2)
                for delta in (step_sz, -step_sz):
                    v1 = max(-2048, min(2048, best_dv[i1] + delta))
                    v2 = max(-2048, min(2048, best_dv[i2] - delta))
                    cand = list(best_dv); cand[i1] = v1; cand[i2] = v2
                    r = eval_dy(cand, best_j)
                    if r[0] < best_r[0] - 1e-6:
                        best_r = r; best_dv = cand; improved = True
                        break
            if not improved: break
        print(f"  step={step_sz:3d}: loss={best_r[0]:7.3f} dp={best_r[1]:6.3f} dyaw={best_r[2]:4d} dlak={best_r[3]:4d} dfv={best_r[4]:.3f} c={best_r[5]} a={best_r[6]&0xfff:03x}")
        if best_r[1] < 0.15 and best_r[2] <= 2 and best_r[4] < 0.02 and best_r[5] >= tc:
            break

    # Test FULL verbatim US[371..1359] tail!!
    jp_gen.copy_to(st286, g); sj.refresh_base()
    for b, sx, sy in best_r[7]: g.step_game(GamePad(b, sx, sy))
    entered = None
    first_bad = None
    gu2 = us_gen.create_game(); su2 = jp_core.FastState(gu2, jp_core.US)
    for i in range(US_L22A1 + TGT + 1): gu2.step_game(pus[i])
    for r2 in range(TGT + 1, 1365):
        pad = pus[US_L22A1 + r2]
        g.step_game(pad); gu2.step_game(pad)
        d = math.sqrt(sum((a-b)**2 for a,b in zip(sj.pos, su2.pos)))
        if d > 15.0 and first_bad is None:
            first_bad = (r2, round(d,1), tuple(round(v,1) for v in sj.pos), tuple(round(v,1) for v in su2.pos), sj.coins, su2.coins)
        if sj.level == 22 and sj.area == 2:
            entered = (r2 + extra, sj.coins, tuple(round(v,1) for v in sj.pos), hex(sj.rng))
            break
    print(f"  --> Tail check: entered_L22A2={entered}, first_drift>15u={first_bad}, end=L{sj.level}A{sj.area} c={sj.coins}")
    return entered, best_r, pads_270_286 + best_r[7]

for ex in (2, 4, 0):
    ent, r, full_seq = run_dyaw_solve(ex)
    if ent:
        with open(f"{ROOT}/tools/old_star_opt/scout-4/v053_rel370_dyaw_e{ex}.json", "w") as fp:
            json.dump({"extra": ex, "entered_volc": ent, "dp": r[1], "dyaw": r[2], "dlak": r[3], "dfv": r[4], "pads_270_370": full_seq}, fp)
        break
