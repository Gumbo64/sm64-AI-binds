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
for rel in range(460):
    gu.step_game(pus[US_L22A1 + rel])
    if 270 <= rel <= 455:
        us_tr[rel] = (su.pos, su.fvel, su.yaw, su.action, su.coins, su.lakitu_yaw)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_L22A1): g.step_game(p53[i])
for rel in range(270): g.step_game(pus[US_L22A1 + rel])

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

TGT = 370; TGT2 = 378
tp, tfv, tyaw, tact, tc, tlak = us_tr[TGT]
tp2, tfv2, tyaw2, tact2, tc2, tlak2 = us_tr[TGT2]

def solve_for_extra(extra, seed_val):
    N = (TGT - 286 + 1) + extra
    n_island = 51 + extra
    rng = random.Random(seed_val)
    jp_gen.copy_to(st286, g); sj.refresh_base()
    seq = []
    for i in range(N):
        u_r = min(370, 286 + i - extra) if i >= extra else 286
        cam_b = pus[US_L22A1 + u_r].button & ~0x8000
        if i < n_island:
            u_idx = min(336, int(round(286 + (i + 3) * 50.0 / max(1, n_island))))
            up = us_tr[u_idx][0]
            ang = int(round(math.atan2(up[0] - sj.pos[0], up[2] - sj.pos[2]) * 32768.0 / math.pi))
            sx, sy = stick_for_yaw(ang, sj.lakitu_yaw)
            p = [cam_b, sx, sy]
        else:
            u_idx = 337 + (i - n_island)
            orig = pus[US_L22A1 + min(370, u_idx)]
            p = [orig.button, orig.stick_x, orig.stick_y]
        g.step_game(GamePad(*p)); seq.append(p)

    def eval_370(c, phase):
        jp_gen.copy_to(st286, g); sj.refresh_base()
        pen = 0.0
        for idx, (b, sx, sy) in enumerate(c):
            g.step_game(GamePad(b, sx, sy))
            if idx == n_island - 1 and sj.pos[1] < 290: pen += 500.0
            if phase == 1 and idx in (15, 30, 45, n_island - 1):
                u_idx = min(336, 286 + int(round(idx * 50.0 / max(1, n_island))))
                up = us_tr[u_idx][0]
                pen += math.hypot(sj.pos[0]-up[0], sj.pos[2]-up[2]) * 0.015
        p = sj.pos
        dp = math.hypot(p[0]-tp[0], p[2]-tp[2])
        dy_h = abs(p[1] - tp[1])
        dyaw = abs(((sj.yaw - tyaw + 32768) % 65536) - 32768)
        dlak = abs(((sj.lakitu_yaw - tlak + 32768) % 65536) - 32768)
        dfv = abs(sj.fvel - tfv)
        c_pen = 1200.0 if sj.coins < tc else 0.0
        a_pen = 500.0 if sj.action != tact else 0.0
        h_pen = 2000.0 if p[1] < 140.0 else 0.0
        if phase == 1:
            loss = dp + 50.0*dy_h + 0.04*dyaw + 0.02*dlak + 20.0*dfv + c_pen + a_pen + h_pen + pen
        else:
            loss = dp + 50.0*dy_h + 0.15*dyaw + 0.04*dlak + 50.0*dfv + c_pen + a_pen + h_pen
        return loss, dp, dyaw, dlak, dfv, sj.coins, sj.action

    best_seq = seq; best_res = eval_370(best_seq, 1); phase = 1
    ground_idx = list(range(0, n_island + 1)) + list(range(N - 8, N))
    for gen in range(110):
        if phase == 1 and best_res[1] < 35.0 and best_res[5] >= tc and best_res[6] == tact:
            phase = 2; best_res = eval_370(best_seq, 2)
        sigma = 38.0 if phase == 1 else (18.0 if best_res[1] > 5.0 else (7.0 if best_res[1] > 1.0 else 2.5))
        cb = None
        for _ in range(16):
            c = [list(x) for x in best_seq]
            k_m = rng.choice([1, 2, 3, 4])
            for _m in range(k_m):
                i0 = rng.choice(ground_idx if phase == 2 else range(N))
                w = rng.randint(1, 4) if best_res[1] > 3.0 else 1
                dx = int(round(rng.gauss(0, sigma))); dy = int(round(rng.gauss(0, sigma)))
                for j in range(i0, min(N, i0 + w)):
                    c[j][1] = max(-128, min(127, c[j][1] + dx))
                    c[j][2] = max(-128, min(127, c[j][2] + dy))
            if rng.random() < (0.20 if phase == 1 else 0.05):
                j0 = rng.randint(max(18, n_island - 5), min(N - 10, n_island + 3))
                for j in range(max(0, n_island - 6), min(N, n_island + 10)): c[j][0] &= ~0x8000
                for j in range(j0, min(N, j0 + 5)): c[j][0] |= 0x8000
            res = eval_370(c, phase)
            if cb is None or res[0] < cb[0][0]: cb = (res, c)
        if cb[0][0] < best_res[0]: best_res, best_seq = cb
        if phase == 2 and best_res[1] < 1.5 and best_res[2] < 60 and best_res[4] < 0.05: break
    print(f"extra=+{extra}f seed={seed_val} Stage A: phase={phase} dp={best_res[1]:.2f} dyaw={best_res[2]} dlak={best_res[3]} dfv={best_res[4]:.3f} c={best_res[5]}")
    if phase != 2 or best_res[1] > 25.0:
        return None

    # Stage B: 14 flat frames on y=152 -> US[378]!
    SPLIT = N - 6
    jp_gen.copy_to(st286, g); sj.refresh_base()
    for b, sx, sy in best_seq[:SPLIT]: g.step_game(GamePad(b, sx, sy))
    st_land = jp_gen.copy(g)
    tail14 = [list(x) for x in best_seq[SPLIT:]] + [[pus[US_L22A1 + r].button, pus[US_L22A1 + r].stick_x, pus[US_L22A1 + r].stick_y] for r in range(371, TGT2 + 1)]
    M = len(tail14)

    def eval_tail(t):
        jp_gen.copy_to(st_land, g); sj.refresh_base()
        for b, sx, sy in t: g.step_game(GamePad(b, sx, sy))
        p = sj.pos
        dp = math.hypot(p[0]-tp2[0], p[2]-tp2[2])
        dy_h = abs(p[1] - tp2[1])
        dyaw = abs(((sj.yaw - tyaw2 + 32768) % 65536) - 32768)
        dlak = abs(((sj.lakitu_yaw - tlak2 + 32768) % 65536) - 32768)
        dfv = abs(sj.fvel - tfv2)
        c_pen = 1200.0 if sj.coins < tc2 else 0.0
        a_pen = 500.0 if sj.action != tact2 else 0.0
        h_pen = 2000.0 if p[1] < 140.0 else 0.0
        loss = dp + 50.0*dy_h + 0.08*dyaw + 0.02*dlak + 50.0*dfv + c_pen + a_pen + h_pen
        return loss, dp, dyaw, dlak, dfv, sj.coins, sj.action

    bt = tail14; br = eval_tail(bt)
    for gen in range(320):
        sigma = 25.0 if gen < 80 else (10.0 if gen < 180 else (4.0 if gen < 260 else 1.5))
        cb = None
        for _ in range(20):
            c = [list(x) for x in bt]
            for _m in range(rng.choice([1, 2, 3])):
                i0 = rng.randint(0, M - 1)
                c[i0][1] = max(-128, min(127, c[i0][1] + int(round(rng.gauss(0, sigma)))))
                c[i0][2] = max(-128, min(127, c[i0][2] + int(round(rng.gauss(0, sigma)))))
            r = eval_tail(c)
            if cb is None or r[0] < cb[0][0]: cb = (r, c)
        if cb[0][0] < br[0]:
            br, bt = cb
            if br[1] < 0.02 and br[2] == 0 and br[4] < 0.01: break
    for step in (6, 2, 1):
        for _p in range(3):
            imp = False
            for i in range(M):
                for ch in (1, 2):
                    for d in (step, -step):
                        nv = max(-128, min(127, bt[i][ch] + d))
                        if nv == bt[i][ch]: continue
                        c = [list(x) for x in bt]; c[i][ch] = nv
                        r = eval_tail(c)
                        if r[0] < br[0] - 1e-6:
                            br, bt = r, c; imp = True; break
            if not imp: break
    print(f"  Stage B FINAL -> US[{TGT2}]: dp={br[1]:.4f} dyaw={br[2]} dlak={br[3]} dfv={br[4]:.4f} c={br[5]}")

    # Replay FULL verbatim US[379..1360]!!
    jp_gen.copy_to(st_land, g); sj.refresh_base()
    for b, sx, sy in bt: g.step_game(GamePad(b, sx, sy))
    gu2 = us_gen.create_game(); su2 = jp_core.FastState(gu2, jp_core.US)
    for i in range(US_L22A1 + TGT2 + 1): gu2.step_game(pus[i])
    entered = None
    for r2 in range(TGT2 + 1, 1365):
        pad = pus[US_L22A1 + r2]
        g.step_game(pad); gu2.step_game(pad)
        d = math.sqrt(sum((a-b)**2 for a,b in zip(sj.pos, su2.pos)))
        if r2 % 200 == 0:
            print(f"    tail r={r2:4d}: d={d:6.2f} c={sj.coins:2d} (US={su2.coins:2d})")
        if sj.level == 22 and sj.area == 2:
            entered = (r2 + extra, sj.coins, tuple(round(v,1) for v in sj.pos), hex(sj.rng))
            print(f"  *** BOOOOOM!! VOLCANO ENTRY AT extra=+{extra}f!! rel={r2+extra} coins={sj.coins} pos={entered[2]} rng={entered[3]} ***")
            return (extra, entered, pads_270_286 + best_seq[:SPLIT] + bt)
    print(f"    no volc: end L{sj.level}A{sj.area} c={sj.coins} pos={tuple(round(v,1) for v in sj.pos)}")
    return None

for ex, sd in [(0, 11), (0, 22), (0, 33), (1, 11), (1, 22), (2, 11), (2, 22)]:
    res = solve_for_extra(ex, sd)
    if res:
        with open(f"{ROOT}/tools/old_star_opt/scout-4/v053_volc_e{ex}.json", "w") as fp:
            json.dump({"extra": res[0], "tgt": TGT2, "entered_volc": res[1], "pads_270_378": res[2]}, fp)
        break
