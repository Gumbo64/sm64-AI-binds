import os, sys, math, ctypes, json
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p53 = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-1/v053_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)
lk = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_lock_r382_mri1_red2.json"))
pab = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_patch_a2b.json"))
l2 = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_link2_e10_1185.json"))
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

coin_pts = []; prev_c = 0
for i in range(JP_L22A1 + 1316):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
    r = i - JP_L22A1
    if r == 1220: t1220 = (sj.pos, sj.yaw, sj.fvel, sj.action)
    elif r == 1315: t1315 = (sj.pos, sj.yaw, sj.fvel, sj.action)
    if 1221 <= r <= 1315 and sj.coins > prev_c: coin_pts.append((r, sj.pos))
    prev_c = sj.coins

g2 = jp_gen.create_game(); sj2 = jp_core.FastState(g2, jp_core.JP)
for i in range(JP_L22A1): g2.step_game(p53[i])
ctypes.c_uint16.from_address(sj2.base + jp_core.JP["gRandomSeed16"]).value = 0xc35c
for r in range(1096):
    o = base_l22[r]
    if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
    g2.step_game(o)
st1096 = jp_gen.copy(g2)

# Step A: Reproduce JP[1220] dp=14.41u
pads_to_1220 = [list(x) for x in l2["pads"]] + [[base_l22[r].button, base_l22[r].stick_x, base_l22[r].stick_y] for r in range(1186, 1221)]
N1 = len(pads_to_1220)
jp_gen.copy_to(st1096, g2); sj2.refresh_base()
for b, sx, sy in pads_to_1220[:N1 - 45]: g2.step_game(GamePad(b, sx, sy))
st_sub1 = jp_gen.copy(g2)
tail1 = pads_to_1220[N1 - 45:]

def eval1220(t_ps):
    jp_gen.copy_to(st_sub1, g2); sj2.refresh_base()
    for b, sx, sy in t_ps: g2.step_game(GamePad(b, sx, sy))
    dp = math.dist(sj2.pos, t1220[0]); dy = abs(s16diff(sj2.yaw, t1220[1])); dfv = abs(sj2.fvel - t1220[2])
    pen = (5000.0 if sj2.action != t1220[3] else 0.0) + (2000.0 * max(0, 84 - sj2.coins))
    return pen + dp + 0.1 * dy + 30.0 * dfv, dp

b1 = eval1220(tail1)
for step in (64, 32, 16, 8, 4, 2, 1):
    for _ in range(2):
        imp = False
        for i in range(len(tail1)):
            for ch in (1, 2):
                orig = tail1[i][ch]
                for d in (step, -step):
                    nv = max(-128, min(127, orig + d))
                    if nv == orig: continue
                    tail1[i][ch] = nv
                    res = eval1220(tail1)
                    if res[0] < b1[0] - 1e-6: b1 = res; orig = nv; imp = True
                    else: tail1[i][ch] = orig
        if not imp: break
pads_1220 = pads_to_1220[:N1 - 45] + tail1

jp_gen.copy_to(st1096, g2); sj2.refresh_base()
for b, sx, sy in pads_1220: g2.step_game(GamePad(b, sx, sy))
st1220 = jp_gen.copy(g2)

# Step B: Optimize r=1221..1360 DIRECTLY into Volcano hole (134.9, 102.0, -77.5) -> L22A2 with c==92!
# Try add_f = 0 (ex2=+10f!), 1 (+11f!), 2 (+12f!) — keep the FASTEST one that enters L22A2 with c==92!
VOLC = (134.9, 102.0, -77.5)

for add_f in (1, 2):
    # Build initial pads from r=1221..1359 (+ add_f inserted at r=1275) + 25 trailing idle frames for warp fade!
    tail = []
    for r in range(1221, 1360):
        tail.append([base_l22[r].button, base_l22[r].stick_x, base_l22[r].stick_y])
        if r == 1275:
            for _ in range(add_f):
                tail.append([0, base_l22[r].stick_x, base_l22[r].stick_y])
    for _ in range(25):
        tail.append([0, 0, 0])
    # First: grab all 8 coins (c==92) AND hit Volcano hole (134.9, 102.0, -77.5) -> L22A2!
    def eval_volc(t_ps):
        jp_gen.copy_to(st1220, g2); sj2.refresh_base()
        min_ds = [1e9] * len(coin_pts)
        min_v = 1e9
        enter_k = None
        for k, (b, sx, sy) in enumerate(t_ps):
            g2.step_game(GamePad(b, sx, sy))
            if sj2.level == 22 and sj2.area == 2:
                enter_k = k
                break
            mp = sj2.pos
            if k < 100:
                for ci, (_, cp) in enumerate(coin_pts):
                    d = math.dist(mp, cp)
                    if d < min_ds[ci]: min_ds[ci] = d
            if k >= 95:
                dv = math.dist(mp, VOLC)
                if dv < min_v: min_v = dv
        c = sj2.coins
        if enter_k is not None and c >= 92:
            # WE ENTERED L22A2 WITH 92 COINS!! Optimize for EARLIEST entry frame enter_k!
            return float(enter_k) - 10000.0, enter_k, c, 0.0
        pen = 0.0
        if c < 92:
            pen += 2000.0 * (92 - c) + sum(min_ds) * 3.0
        if enter_k is None:
            pen += 5000.0 + min_v * 5.0
        else:
            pen += float(enter_k)
        return pen, enter_k, c, min_v

    best = eval_volc(tail)
    print(f"\n=== add_f={add_f} (ex2_base=+{10+add_f}f) init: score={best[0]:.1f} enter_k={best[1]} c={best[2]} min_v={best[3]:.1f} ===")
    for cycle in range(2):
        for step in (64, 32, 16, 8, 4, 2, 1):
            for _ in range(2):
                imp = False
                # Only need to edit up to min(len(tail), enter_k+1 if enter_k else 125)
                hi = min(len(tail), (best[1] - 20) if best[1] is not None else 125)
                for i in range(max(1, hi)):
                    for ch in (1, 2):
                        orig = tail[i][ch]
                        for d in (step, -step):
                            nv = max(-128, min(127, orig + d))
                            if nv == orig: continue
                            tail[i][ch] = nv
                            res = eval_volc(tail)
                            if res[0] < best[0] - 1e-6: best = res; orig = nv; imp = True
                            else: tail[i][ch] = orig
                if not imp: break
            print(f"  c{cycle} step={step:2d}: score={best[0]:.1f} enter_k={best[1]} c={best[2]} min_v={best[3]:.1f}")
            if best[1] is not None and best[2] >= 92:
                print(f"    *** ENTERED L22A2!! enter_k={best[1]} (L22A1_total={1096+len(pads_1220)+best[1]+1}f, ex2_eff={1096+len(pads_1220)+best[1]+1-1360:+d}f!) c={best[2]} ***")
        if best[1] is not None and best[2] >= 92:
            break

    if best[1] is not None and best[2] >= 92:
        tail_trim = tail[:best[1] + 1]
        full_l2 = pads_1220 + tail_trim
        ex2_eff = 1096 + len(full_l2) - 1360
        print(f"\nVERIFYING DIRECT VOLCANO ENTRY (ex2_eff={ex2_eff:+d}f, L22A1_len={1096+len(full_l2)}f) on all 4 seeds:")
        ok_all = True
        for label, rng_inj in [("base_l22 (91c)", None), ("off=-10 (92c)", 0xc35c), ("off=-6 (92c)", 0x16ab), ("off=+3 (92c)", 0x1a77)]:
            g3 = jp_gen.create_game(); sj3 = jp_core.FastState(g3, jp_core.JP)
            for i in range(JP_L22A1): g3.step_game(p53[i])
            if rng_inj is not None:
                ctypes.c_uint16.from_address(sj3.base + jp_core.JP["gRandomSeed16"]).value = rng_inj
            for r in range(1096):
                o = base_l22[r]
                if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
                g3.step_game(o)
            for b, sx, sy in full_l2: g3.step_game(GamePad(b, sx, sy))
            print(f"  {label:16s}: L{sj3.level}A{sj3.area} coins={sj3.coins} pos=({sj3.pos[0]:.1f},{sj3.pos[1]:.1f},{sj3.pos[2]:.1f})")
            if rng_inj is not None and not (sj3.level == 22 and sj3.area == 2 and sj3.coins >= 92):
                ok_all = False
        if ok_all:
            out_path = f"{ROOT}/tools/old_star_opt/scout-4/v053_link2_DIRECT_VOLCANO.json"
            json.dump({"ex2_eff": ex2_eff, "r_start": 1096, "l22a1_len": 1096 + len(full_l2), "pads": full_l2}, open(out_path, "w"))
            print(f"\n*** BOOM!! LINK 2 100% BANKED AT ex2_eff={ex2_eff:+d}f -> 92 COINS IN L22A2 VOLCANO ON ALL 3 SEEDS!! SAVED {out_path}!! ***")
            break
