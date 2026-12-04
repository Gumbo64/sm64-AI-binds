import os, sys, math, ctypes, json, time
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

# === PART 1: Lock ops=[('shift', 515, 515, 516, 517)] onto JP[578] at extra = +1f, +2f! ===
START_1 = 512; TGT_1 = 578
for i in range(JP_L22A1 + START_1): g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
st512 = jp_gen.copy(g)
for r in range(START_1, TGT_1 + 1): g.step_game(base_l22[r])
t1_pos = sj.pos; t1_yaw = sj.yaw; t1_fv = sj.fvel; t1_act = sj.action; t1_c = sj.coins
t1_lak = ctypes.c_int16.from_address(sj.base + jp_core.JP["gLakituState"] + 0x5c).value
print(f"=== PART 1: LOCK ops=515->516..517 ONTO JP[{TGT_1}] (extra=+1,+2f) ===")

for ex1 in [1, 2]:
    N = (TGT_1 + ex1) - START_1 + 1
    pads = []
    for i in range(N):
        r = START_1 + i
        u_idx = min(TGT_1, r - ex1) if r >= 530 else r
        o = base_l22[u_idx]
        b = o.button
        if r == 515: b &= ~0x8000
        elif r in (516, 517): b |= 0x8000
        pads.append([b, o.stick_x, o.stick_y])
    def eval1(pads):
        jp_gen.copy_to(st512, g); sj.refresh_base()
        for b, sx, sy in pads: g.step_game(GamePad(b, sx, sy))
        p = sj.pos
        dp = math.sqrt((p[0]-t1_pos[0])**2 + (p[1]-t1_pos[1])**2 + (p[2]-t1_pos[2])**2)
        dy = abs(s16diff(sj.yaw, t1_yaw))
        dfv = abs(sj.fvel - t1_fv)
        lak = ctypes.c_int16.from_address(sj.base + jp_core.JP["gLakituState"] + 0x5c).value
        dlak = abs(s16diff(lak, t1_lak))
        act_pen = 0.0 if (sj.action & 0xfff) == (t1_act & 0xfff) else 5000.0
        c_pen = 0.0 if sj.coins >= t1_c else 500.0 * (t1_c - sj.coins)
        return dp + dy * 0.05 + dfv * 10.0 + dlak * 0.1 + act_pen + c_pen, dp, dy, dfv, sj.coins
    best = eval1(pads)
    for step in [25, 12, 6, 3, 1]:
        for rnd in range(4):
            imp = False
            for idx in range(N):
                for ci in (1, 2):
                    orig = pads[idx][ci]
                    for delta in (step, -step):
                        nv = max(-128, min(127, orig + delta))
                        if nv == orig: continue
                        pads[idx][ci] = nv
                        res = eval1(pads)
                        if res[0] < best[0] - 1e-6:
                            best = res; orig = nv; imp = True
                        else:
                            pads[idx][ci] = orig
            if not imp: break
    # Replay to Volcano!
    jp_gen.copy_to(st512, g); sj.refresh_base()
    for b, sx, sy in pads: g.step_game(GamePad(b, sx, sy))
    c642 = 0; mri2 = 0
    for r in range(TGT_1 + 1, 1360):
        g.step_game(base_l22[r])
        if r == 642: c642 = sj.coins
        if r == 978:
            o28 = sj.base + jp_core.JP["gObjectPool"] + 28 * 0x260
            mri2 = ctypes.c_int32.from_address(o28 + 0x14c).value
    print(f"  ex1=+{ex1}f: dp578={best[1]:.5f} dy={best[2]} dfv={best[3]:.5f} | c642={c642} mri2={mri2} | Volcano: L{sj.level}A{sj.area} c={sj.coins}")
    if sj.level == 22 and sj.area == 2 and sj.coins >= 87:
        json.dump({"extra": ex1, "start_rel": START_1, "tgt": TGT_1, "pads": pads, "coins": sj.coins, "mri2": mri2},
                  open(f"{ROOT}/tools/old_star_opt/scout-4/v053_p1_87c_e{ex1}.json", "w"))

# === PART 2: Lock st1096 (+5 BC ALREADY IN POCKET!) onto JP[1160] (y=307 island, fv=64.0!) at extra = +7, +8, +9f! ===
TGT_2 = 1160
jp_gen.copy_to(st512, g); sj.refresh_base()
for r in range(START_1, TGT_2 + 1): g.step_game(base_l22[r])
t2_pos = sj.pos; t2_yaw = sj.yaw; t2_fv = sj.fvel; t2_act = sj.action
t2_lak = ctypes.c_int16.from_address(sj.base + jp_core.JP["gLakituState"] + 0x5c).value
print(f"\n=== PART 2: LOCK st1096 (c=75!) ONTO JP[{TGT_2}] (pos={tuple(round(v,1) for v in t2_pos)} yaw={t2_yaw} fv={t2_fv:.2f}) ===")

g2 = jp_gen.create_game(); sj2 = jp_core.FastState(g2, jp_core.JP)
for i in range(JP_L22A1 + 1096):
    if i < JP_L22A1: g2.step_game(p53[i])
    else:
        r = i - JP_L22A1; o = base_l22[r]
        if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
        g2.step_game(o)
st1096 = jp_gen.copy(g2)

for ex2 in [7, 8, 9]:
    N = (TGT_2 + ex2) - 1096 + 1
    # Two hops on lava just like US (r_hop1 ~ 1113+ex2, r_hop2 ~ 1137+ex2 -> lands on y=307 at 1155+ex2, locks JP[1160]!)
    best_ws = None
    for d1 in [-3, -2, -1, 0, 1]:
        for d2 in [-2, -1, 0, 1, 2]:
            rh1 = 1113 + ex2 + d1; rh2 = 1137 + ex2 + d2
            pads = []
            for i in range(N):
                r = 1096 + i
                u_idx = max(1096, min(TGT_2, r - ex2))
                o = base_l22[u_idx]
                b = o.button & ~0x8000
                if rh1 <= r <= rh1 + 6: b |= 0x8000
                elif rh2 <= r <= rh2 + 7: b |= 0x8000
                pads.append([b, o.stick_x, o.stick_y])
            jp_gen.copy_to(st1096, g2); sj2.refresh_base()
            for b, sx, sy in pads: g2.step_game(GamePad(b, sx, sy))
            if abs(sj2.pos[1] - 307.0) < 5.0 and (sj2.action & 0xfff) == 0x446:
                dp = math.hypot(sj2.pos[0]-t2_pos[0], sj2.pos[2]-t2_pos[2])
                if best_ws is None or dp < best_ws[0]:
                    best_ws = (dp, rh1, rh2, pads)
    if not best_ws:
        print(f"  ex2=+{ex2}f: no warm start landed on y=307")
        continue
    print(f"  ex2=+{ex2}f warm ON y=307: dp={best_ws[0]:.1f} rh=({best_ws[1]},{best_ws[2]})")
    pads = best_ws[3]
    def eval2(pads):
        jp_gen.copy_to(st1096, g2); sj2.refresh_base()
        for b, sx, sy in pads: g2.step_game(GamePad(b, sx, sy))
        p = sj2.pos
        dp = math.sqrt((p[0]-t2_pos[0])**2 + (p[1]-t2_pos[1])**2 + (p[2]-t2_pos[2])**2)
        dy = abs(s16diff(sj2.yaw, t2_yaw))
        dfv = abs(sj2.fvel - t2_fv)
        lak = ctypes.c_int16.from_address(sj2.base + jp_core.JP["gLakituState"] + 0x5c).value
        dlak = abs(s16diff(lak, t2_lak))
        act_pen = 0.0 if (sj2.action & 0xfff) == (t2_act & 0xfff) else 5000.0
        y_pen = 2000.0 if abs(p[1] - 307.0) > 5.0 else 0.0
        return dp + dy * 0.05 + dfv * 10.0 + dlak * 0.1 + act_pen + y_pen, dp, dy, dfv
    best = eval2(pads)
    for step in [25, 12, 6, 3, 1]:
        for rnd in range(4):
            imp = False
            for idx in range(N):
                for ci in (1, 2):
                    orig = pads[idx][ci]
                    for delta in (step, -step):
                        nv = max(-128, min(127, orig + delta))
                        if nv == orig: continue
                        pads[idx][ci] = nv
                        res = eval2(pads)
                        if res[0] < best[0] - 1e-6:
                            best = res; orig = nv; imp = True
                        else:
                            pads[idx][ci] = orig
            if not imp: break
    jp_gen.copy_to(st1096, g2); sj2.refresh_base()
    for b, sx, sy in pads: g2.step_game(GamePad(b, sx, sy))
    for r in range(TGT_2 + 1, 1360): g2.step_game(base_l22[r])
    print(f"  => ex2=+{ex2}f: dp1160={best[1]:.5f} dy={best[2]} dfv={best[3]:.5f} | Volcano: L{sj2.level}A{sj2.area} coins={sj2.coins} pos={tuple(round(v,1) for v in sj2.pos)}")
    if sj2.level == 22 and sj2.area == 2 and sj2.coins >= 91:
        print(f"  *** BOOM!! +{ex2}f 91-COIN VOLCANO ENTRY LOCKED!! ***")
        json.dump({"extra": ex2, "start_rel": 1096, "tgt": TGT_2, "pads": pads, "dp": best[1], "coins_end": sj2.coins},
                  open(f"{ROOT}/tools/old_star_opt/scout-4/v053_s2_91c_1160_e{ex2}.json", "w"))
        break
