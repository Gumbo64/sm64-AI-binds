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

# Step to rel=286 using our PROVEN jrel=278 hold=5 orig.stick wall-clear! (fv=59.5, on y=307, d=79.5u from US!)
pads_270_286 = []
for rel in range(270, 286):
    orig = pus[US_L22A1 + rel]
    btn = orig.button
    if 275 <= rel <= 284:
        btn = (btn & ~0x8000) | (0x8000 if 278 <= rel < 283 else 0)
    pads_270_286.append([btn, orig.stick_x, orig.stick_y])
    g.step_game(GamePad(btn, orig.stick_x, orig.stick_y))
st286 = jp_gen.copy(g)
print(f"Start st286 (PROVEN WALL CLEAR): pos={tuple(round(v,1) for v in sj.pos)} fv={sj.fvel:.2f} y={sj.yaw} a={sj.action&0xfff:03x}")

def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

# Optimize ONLY rel=286..370 (85 frames -> US[370], where fv AUTOMATICALLY clamps to 64.000 on y=152!)
# First test extra=0, then extra=1, extra=2!
TGT = 370
tp, tfv, tyaw, tact, tc, tlak = us_tr[TGT]

def run_solve(extra):
    N = (TGT - 286 + 1) + extra # 85 + extra frames!
    rng = random.Random(42 + extra * 7)
    # Build smooth pure-pursuit seed on y=307 (286..336+extra), then US jump (337..370)!
    jp_gen.copy_to(st286, g); sj.refresh_base()
    seq = []
    n_island = 51 + extra # 286..336 + extra
    for i in range(N):
        if i < n_island:
            u_idx = min(336, int(round(286 + (i + 3) * 50.0 / max(1, n_island))))
            up = us_tr[u_idx][0]
            ang = int(round(math.atan2(up[0] - sj.pos[0], up[2] - sj.pos[2]) * 32768.0 / math.pi))
            sx, sy = stick_for_yaw(ang, sj.lakitu_yaw)
            p = [0, sx, sy]
        else:
            u_idx = 337 + (i - n_island)
            orig = pus[US_L22A1 + min(370, u_idx)]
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
            loss = dp + 5.0*dy_h + 0.04*dyaw + 0.02*dlak + 20.0*dfv + c_pen + a_pen + pen
        else:
            loss = dp + 10.0*dy_h + 0.12*dyaw + 0.05*dlak + 40.0*dfv + c_pen + a_pen + (300.0 if sj.pos[1] < 140 else 0.0)
        return loss, dp, dyaw, dlak, dfv, sj.coins, sj.action, p

    best_seq = seq
    best_res = eval_c(best_seq, 1)
    print(f"\n=== extra=+{extra}f (N={N}): init loss={best_res[0]:.1f} dp={best_res[1]:.1f} dyaw={best_res[2]} dfv={best_res[4]:.2f} c={best_res[5]} a={best_res[6]&0xfff:03x} ===")
    phase = 1
    for gen in range(420):
        if phase == 1 and (gen == 90 or (best_res[1] < 25.0 and best_res[5] >= tc and best_res[6] == tact)):
            phase = 2
            best_res = eval_c(best_seq, 2)
            print(f"  [Phase 2 at gen={gen}] loss={best_res[0]:.2f} dp={best_res[1]:.2f} dyaw={best_res[2]} dlak={best_res[3]} dfv={best_res[4]:.3f} c={best_res[5]}")
        sigma = 35.0 if gen < 60 else (16.0 if gen < 160 else (6.0 if gen < 270 else (2.5 if gen < 350 else 1.0)))
        cb = None
        for _ in range(16):
            c = [list(x) for x in best_seq]
            k_m = rng.choice([1, 2, 4]) if gen < 220 else rng.choice([1, 2])
            for _m in range(k_m):
                i0 = rng.randint(0, N - 1)
                w = rng.randint(1, 5) if gen < 220 else rng.randint(1, 2)
                dx = int(round(rng.gauss(0, sigma)))
                dy = int(round(rng.gauss(0, sigma)))
                for j in range(i0, min(N, i0 + w)):
                    c[j][1] = max(-128, min(127, c[j][1] + dx))
                    c[j][2] = max(-128, min(127, c[j][2] + dy))
            if phase == 1 and rng.random() < 0.15:
                # shift jump frame around n_island +- 2
                j0 = rng.randint(max(20, n_island - 3), min(N - 10, n_island + 3))
                for j in range(max(0, n_island - 5), min(N, n_island + 10)): c[j][0] &= ~0x8000
                for j in range(j0, min(N, j0 + 5)): c[j][0] |= 0x8000
            res = eval_c(c, phase)
            if cb is None or res[0] < cb[0][0]: cb = (res, c)
        if cb[0][0] < best_res[0]:
            best_res, best_seq = cb
            if gen % 40 == 0 or (phase == 2 and best_res[1] < 0.8):
                print(f"  gen={gen:3d} loss={best_res[0]:7.3f} dp={best_res[1]:6.3f} dyaw={best_res[2]:4d} dlak={best_res[3]:4d} dfv={best_res[4]:.3f} c={best_res[5]}")
            if phase == 2 and best_res[1] < 0.10 and best_res[2] <= 2 and best_res[3] <= 15 and best_res[4] < 0.02 and best_res[5] >= tc:
                print(f"  *** SURGICAL SUB-0.10u LOCK AT extra=+{extra}f!! ***")
                break
    # Replay verbatim US[371..1360]!
    jp_gen.copy_to(st286, g); sj.refresh_base()
    for b, sx, sy in best_seq: g.step_game(GamePad(b, sx, sy))
    entered = None
    for r2 in range(TGT + 1, 1365):
        g.step_game(pus[US_L22A1 + r2])
        if sj.level == 22 and sj.area == 2:
            entered = (r2 + extra, sj.coins, tuple(round(v,1) for v in sj.pos), hex(sj.rng))
            break
    print(f"  --> Verbatim US[371..1359] replay: entered_L22A2={entered} (end L{sj.level}A{sj.area} c={sj.coins} pos={tuple(round(v,1) for v in sj.pos)})")
    return entered, best_res, pads_270_286 + best_seq

for ex in (0, 2, 4):
    ent, res, full_seq = run_solve(ex)
    if ent:
        with open(f"{ROOT}/tools/old_star_opt/scout-4/v053_rel370_win_e{ex}.json", "w") as fp:
            json.dump({"extra": ex, "entered_volc": ent, "dp": res[1], "dyaw": res[2], "dlak": res[3], "dfv": res[4], "pads_270_370": full_seq}, fp)
        break
