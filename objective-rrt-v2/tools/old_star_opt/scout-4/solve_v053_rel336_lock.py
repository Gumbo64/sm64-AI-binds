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

def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

# Step 1: Check max fv we can land on y=307 with at rel=285 by holding forward during jrel=278 jump!
jp_gen.copy_to(st270, g); sj.refresh_base()
seed_init = []
for rel in range(270, 337):
    orig = pus[US_L22A1 + rel]
    if 278 <= rel <= 284:
        sx, sy = stick_for_yaw(sj.yaw, sj.lakitu_yaw)
        btn = 0x8000 if rel <= 282 else 0
        p = [btn, sx, sy]
    else:
        p = [orig.button & ~0x8000 if 275 <= rel <= 285 else orig.button, orig.stick_x, orig.stick_y]
    g.step_game(GamePad(*p)); seed_init.append(p)
    if rel in (284, 285, 286):
        print(f"  forward-jump rel={rel}: pos={tuple(round(v,1) for v in sj.pos)} fv={sj.fvel:.2f} (US={us_tr[rel][1]:.2f}) y={sj.yaw} a={sj.action&0xfff:03x}")

# Step 2: Optimize rel=270..336 (+extra frames, trying extra=0 and extra=2!) to match US[336] EXACTLY (dp < 0.05u, dyaw=0, dfv < 0.02, dlak < 15)!
TGT = 336
tp, tfv, tyaw, tact, tc, tlak = us_tr[TGT]

def solve_for_extra(extra):
    rng = random.Random(42 + extra)
    # Build clean initial seed by pure-pursuit on y=307 after forward-jump!
    jp_gen.copy_to(st270, g); sj.refresh_base()
    seq = []
    N = (TGT - 270 + 1) + extra
    for i in range(N):
        r = 270 + i
        if r < 278:
            orig = pus[US_L22A1 + r]
            p = [orig.button & ~0x8000, orig.stick_x, orig.stick_y]
        elif r <= 284:
            sx, sy = stick_for_yaw(sj.yaw, sj.lakitu_yaw)
            p = [0x8000 if r <= 282 else 0, sx, sy]
        else:
            # Pure pursuit toward US[min(TGT, 285 + (r-285) * (TGT-285)/(N-15) + 2)]
            u_idx = min(TGT, int(round(285 + (i - 15 + 2) * (TGT - 285) / max(1, N - 15))))
            up = us_tr[u_idx][0]
            ang = int(round(math.atan2(up[0] - sj.pos[0], up[2] - sj.pos[2]) * 32768.0 / math.pi))
            sx, sy = stick_for_yaw(ang, sj.lakitu_yaw)
            p = [0, sx, sy]
        g.step_game(GamePad(*p)); seq.append(p)

    def eval_c(c):
        jp_gen.copy_to(st270, g); sj.refresh_base()
        # Keep Mario on y=307 island (after rel=285) and not in lava!
        bad = 0.0
        for idx, (b, sx, sy) in enumerate(c):
            g.step_game(GamePad(b, sx, sy))
            if idx >= 16 and sj.pos[1] < 290: bad += 100.0
        p = sj.pos
        dp = math.hypot(p[0]-tp[0], p[2]-tp[2])
        dy_h = abs(p[1] - tp[1])
        dyaw = abs(((sj.yaw - tyaw + 32768) % 65536) - 32768)
        dlak = abs(((sj.lakitu_yaw - tlak + 32768) % 65536) - 32768)
        dfv = abs(sj.fvel - tfv)
        act_pen = 500.0 if sj.action != tact else 0.0
        loss = dp + 5.0*dy_h + 0.05*dyaw + 0.03*dlak + 40.0*dfv + act_pen + bad
        return loss, dp, dyaw, dlak, dfv, sj.action, p

    best_seq = seq
    best_res = eval_c(best_seq)
    print(f"\n=== extra=+{extra}f (N={N}f -> US[336]): init loss={best_res[0]:.2f} dp={best_res[1]:.1f} dyaw={best_res[2]} dfv={best_res[4]:.2f} ===")
    for gen in range(350):
        sigma = 35.0 if gen < 60 else (15.0 if gen < 150 else (5.0 if gen < 240 else 1.5))
        cb = None
        for _ in range(16):
            c = [list(x) for x in best_seq]
            k_m = rng.choice([1, 2, 4]) if gen < 200 else rng.choice([1, 2])
            for _m in range(k_m):
                i0 = rng.randint(5, N - 1)
                w = rng.randint(1, 5) if gen < 200 else rng.randint(1, 2)
                dx = int(round(rng.gauss(0, sigma)))
                dy = int(round(rng.gauss(0, sigma)))
                for j in range(i0, min(N, i0 + w)):
                    c[j][1] = max(-128, min(127, c[j][1] + dx))
                    c[j][2] = max(-128, min(127, c[j][2] + dy))
            # Allow tiny 1-frame hop on y=307 if dfv > 0.3 (boosts fv from 62.5 -> 63.2!)
            if gen < 120 and best_res[4] > 0.25 and rng.random() < 0.15:
                jh = rng.randint(20, N - 15)
                c[jh][0] ^= 0x8000
            res = eval_c(c)
            if cb is None or res[0] < cb[0][0]: cb = (res, c)
        if cb[0][0] < best_res[0]:
            best_res, best_seq = cb
            if gen % 40 == 0 or best_res[1] < 0.5:
                print(f"  gen={gen:3d} loss={best_res[0]:7.3f} dp={best_res[1]:6.3f} dyaw={best_res[2]:4d} dlak={best_res[3]:4d} dfv={best_res[4]:.3f} a={best_res[5]&0xfff:03x}")
            if best_res[1] < 0.08 and best_res[2] <= 2 and best_res[4] < 0.02 and best_res[3] <= 20:
                print(f"  *** SURGICAL SUB-0.08u LOCK AT extra=+{extra}f!! ***")
                break
    # Replay US[337..1359] verbatim!
    jp_gen.copy_to(st270, g); sj.refresh_base()
    for b, sx, sy in best_seq: g.step_game(GamePad(b, sx, sy))
    entered = None
    for r2 in range(TGT + 1, 1365):
        g.step_game(pus[US_L22A1 + r2])
        if sj.level == 22 and sj.area == 2:
            entered = (r2 + extra, sj.coins, tuple(round(v,1) for v in sj.pos), hex(sj.rng))
            break
    print(f"  --> Verbatim US[337..1359] replay: entered_L22A2={entered} (end L{sj.level}A{sj.area} c={sj.coins} pos={tuple(round(v,1) for v in sj.pos)})")
    return entered, best_res, best_seq

for ex in (0, 2):
    ent, res, seq = solve_for_extra(ex)
    if ent:
        with open(f"{ROOT}/tools/old_star_opt/scout-4/v053_rel336_lock_e{ex}.json", "w") as fp:
            json.dump({"extra": ex, "entered_volc": ent, "dp": res[1], "dyaw": res[2], "dfv": res[4], "pads_270_336": seq}, fp)
        break
