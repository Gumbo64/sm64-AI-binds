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
for rel in range(385):
    gu.step_game(pus[US_L22A1 + rel])
    if 270 <= rel <= 382:
        us_tr[rel] = (su.pos, su.fvel, su.yaw, su.action, su.coins, su.lakitu_yaw)

# Pick TGT = 380 (where Mario is cruising flat on y=152 with fv=64.000 and turning < 2048/f so yaw snaps EXACTLY!)
TGT = 380
for r in range(370, 381):
    p, fv, y, a, c, lk = us_tr[r]
    print(f"US rel={r}: pos=({p[0]:7.1f},{p[1]:5.1f},{p[2]:7.1f}) fv={fv:5.2f} y={y:6d} lk={lk:6d} c={c}")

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

tp, tfv, tyaw, tact, tc, tlak = us_tr[TGT]

def solve_to_380(extra=5, seed_val=72):
    N = (TGT - 286 + 1) + extra
    n_island = 51 + extra
    rng = random.Random(seed_val)
    jp_gen.copy_to(st286, g); sj.refresh_base()
    seq = []
    for i in range(N):
        u_r = min(TGT, 286 + i - extra) if i >= extra else 286
        cam_b = pus[US_L22A1 + u_r].button & ~0x8000
        if i < n_island:
            u_idx = min(336, int(round(286 + (i + 3) * 50.0 / max(1, n_island))))
            up = us_tr[u_idx][0]
            ang = int(round(math.atan2(up[0] - sj.pos[0], up[2] - sj.pos[2]) * 32768.0 / math.pi))
            sx, sy = stick_for_yaw(ang, sj.lakitu_yaw)
            p = [cam_b, sx, sy]
        else:
            u_idx = 337 + (i - n_island)
            orig = pus[US_L22A1 + min(TGT, u_idx)]
            p = [orig.button, orig.stick_x, orig.stick_y]
        g.step_game(GamePad(*p)); seq.append(p)

    def eval_c(c, phase):
        jp_gen.copy_to(st286, g); sj.refresh_base()
        pen = 0.0
        for idx, (b, sx, sy) in enumerate(c):
            g.step_game(GamePad(b, sx, sy))
            if idx == n_island - 1 and sj.pos[1] < 290: pen += 300.0
            if phase == 1 and idx in (15, 30, 45, n_island - 1):
                u_idx = min(336, 286 + int(round(idx * 50.0 / max(1, n_island))))
                up = us_tr[u_idx][0]
                pen += math.hypot(sj.pos[0]-up[0], sj.pos[2]-up[2]) * 0.02
        p = sj.pos
        dp = math.hypot(p[0]-tp[0], p[2]-tp[2])
        dy_h = abs(p[1] - tp[1])
        dyaw = abs(((sj.yaw - tyaw + 32768) % 65536) - 32768)
        dlak = abs(((sj.lakitu_yaw - tlak + 32768) % 65536) - 32768)
        dfv = abs(sj.fvel - tfv)
        c_pen = 400.0 if sj.coins < tc else 0.0
        a_pen = 500.0 if sj.action != tact else 0.0
        if phase == 1:
            loss = dp + 5.0*dy_h + 0.05*dyaw + 0.02*dlak + 20.0*dfv + c_pen + a_pen + pen
        else:
            loss = dp + 10.0*dy_h + 0.30*dyaw + 0.05*dlak + 60.0*dfv + c_pen + a_pen
        return loss, dp, dyaw, dlak, dfv, sj.coins, sj.action, p

    best_seq = seq
    best_res = eval_c(best_seq, 1)
    phase = 1
    ground_idx = list(range(0, n_island + 1)) + list(range(N - 16, N))
    for gen in range(320):
        if phase == 1 and best_res[1] < 35.0 and best_res[5] >= tc and best_res[6] == tact:
            phase = 2
            best_res = eval_c(best_seq, 2)
            print(f"  [extra=+{extra}f Phase 2 at gen={gen}] loss={best_res[0]:.2f} dp={best_res[1]:.2f} dyaw={best_res[2]} dlak={best_res[3]} dfv={best_res[4]:.3f} c={best_res[5]}")
        sigma = 35.0 if phase == 1 else (18.0 if best_res[1] > 4.0 else (6.0 if best_res[1] > 0.8 else 2.0))
        cb = None
        for _ in range(16):
            c = [list(x) for x in best_seq]
            k_m = rng.choice([1, 2, 3, 4])
            for _m in range(k_m):
                i0 = rng.choice(ground_idx if phase == 2 else range(N))
                w = rng.randint(1, 3) if best_res[1] > 2.0 else 1
                dx = int(round(rng.gauss(0, sigma)))
                dy = int(round(rng.gauss(0, sigma)))
                for j in range(i0, min(N, i0 + w)):
                    c[j][1] = max(-128, min(127, c[j][1] + dx))
                    c[j][2] = max(-128, min(127, c[j][2] + dy))
            if phase == 1 and rng.random() < 0.16:
                j0 = rng.randint(max(20, n_island - 4), min(N - 18, n_island + 4))
                for j in range(max(0, n_island - 6), min(N, n_island + 10)): c[j][0] &= ~0x8000
                for j in range(j0, min(N, j0 + 5)): c[j][0] |= 0x8000
            res = eval_c(c, phase)
            if cb is None or res[0] < cb[0][0]: cb = (res, c)
        if cb[0][0] < best_res[0]:
            best_res, best_seq = cb
            if phase == 2 and (gen % 25 == 0 or best_res[1] < 0.5):
                print(f"    gen={gen:3d} loss={best_res[0]:7.3f} dp={best_res[1]:6.3f} dyaw={best_res[2]:4d} dlak={best_res[3]:4d} dfv={best_res[4]:.3f} c={best_res[5]}")
            if phase == 2 and best_res[1] < 0.05 and best_res[2] == 0 and best_res[3] <= 5 and best_res[4] < 0.01:
                print("    *** BIT-EXACT SUB-0.05u + dyaw=0 LOCK!! ***")
                break

    if phase == 2:
        for step in (10, 4, 2, 1):
            for _p in range(3):
                imp = False
                for idx in ground_idx:
                    for ch in (1, 2):
                        for d in (step, -step):
                            nv = max(-128, min(127, best_seq[idx][ch] + d))
                            if nv == best_seq[idx][ch]: continue
                            c = [list(x) for x in best_seq]; c[idx][ch] = nv
                            r = eval_c(c, 2)
                            if r[0] < best_res[0] - 1e-6:
                                best_res, best_seq = r, c; imp = True; break
                if not imp: break
            print(f"  [Polish step={step:2d}] loss={best_res[0]:7.3f} dp={best_res[1]:6.3f} dyaw={best_res[2]:4d} dlak={best_res[3]:4d} dfv={best_res[4]:.3f} c={best_res[5]}")
            if best_res[1] < 0.04 and best_res[2] == 0 and best_res[4] < 0.01:
                break

    # Test FULL verbatim US[381..1360] tail!!
    jp_gen.copy_to(st286, g); sj.refresh_base()
    for b, sx, sy in best_seq: g.step_game(GamePad(b, sx, sy))
    entered = None; first_bad = None
    gu2 = us_gen.create_game(); su2 = jp_core.FastState(gu2, jp_core.US)
    for i in range(US_L22A1 + TGT + 1): gu2.step_game(pus[i])
    for r2 in range(TGT + 1, 1365):
        pad = pus[US_L22A1 + r2]
        g.step_game(pad); gu2.step_game(pad)
        d = math.sqrt(sum((a-b)**2 for a,b in zip(sj.pos, su2.pos)))
        if d > 20.0 and first_bad is None:
            first_bad = (r2, round(d,1), tuple(round(v,1) for v in sj.pos), tuple(round(v,1) for v in su2.pos), sj.coins, su2.coins)
        if sj.level == 22 and sj.area == 2:
            entered = (r2 + extra, sj.coins, tuple(round(v,1) for v in sj.pos), hex(sj.rng))
            break
    print(f"  ==> extra=+{extra}f TAIL: entered_L22A2={entered}, first_drift>20u={first_bad}, end=L{sj.level}A{sj.area} c={sj.coins}")
    return entered, best_res, pads_270_286 + best_seq

for ex, sd in [(5, 72), (5, 73), (4, 74)]:
    ent, res, full_seq = solve_to_380(ex, sd)
    if ent and ent[1] >= 75:
        with open(f"{ROOT}/tools/old_star_opt/scout-4/v053_rel380_win_e{ex}.json", "w") as fp:
            json.dump({"extra": ex, "entered_volc": ent, "dp": res[1], "dyaw": res[2], "dlak": res[3], "dfv": res[4], "pads_270_380": full_seq}, fp)
        break
