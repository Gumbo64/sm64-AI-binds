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

START_S2 = 1013; TGT = 1088
jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_L22A1 + START_S2):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
st1013 = jp_gen.copy(g)
for r in range(START_S2, TGT + 1): g.step_game(base_l22[r])
t_pos = sj.pos; t_yaw = sj.yaw; t_fv = sj.fvel; t_act = sj.action
t_lak = ctypes.c_int16.from_address(sj.base + jp_core.JP["gLakituState"] + 0x5c).value
c1088_base = sj.coins
print(f"Target JP[{TGT}]: pos={tuple(round(v,2) for v in t_pos)} yaw={t_yaw} fv={t_fv:.3f} c={c1088_base}")

for extra in [2, 3, 4]:
    N = (TGT + extra) - START_S2 + 1
    pads = []
    for i in range(N):
        r = START_S2 + i
        o = base_l22[min(r, TGT)]
        b = o.button
        if r in (1058, 1064, 1065): b &= ~0x8000
        elif r > TGT: b = base_l22[TGT].button & ~0x8000
        pads.append([b, o.stick_x, o.stick_y])
    def eval_s2(pads):
        jp_gen.copy_to(st1013, g); sj.refresh_base()
        for b, sx, sy in pads: g.step_game(GamePad(b, sx, sy))
        p = sj.pos; yw = sj.yaw; fv = sj.fvel; act = sj.action; co = sj.coins
        lak = ctypes.c_int16.from_address(sj.base + jp_core.JP["gLakituState"] + 0x5c).value
        for r in range(1089, 1098): g.step_game(base_l22[r])
        got_bc = (sj.coins >= c1088_base + 5)
        dp = math.sqrt((p[0]-t_pos[0])**2 + (p[1]-t_pos[1])**2 + (p[2]-t_pos[2])**2)
        dy = abs(s16diff(yw, t_yaw))
        dfv = abs(fv - t_fv)
        dlak = abs(s16diff(lak, t_lak))
        act_pen = 0.0 if (act & 0xfff) == (t_act & 0xfff) else 5000.0
        c_pen = 0.0 if co >= c1088_base else 500.0 * (c1088_base - co)
        bc_pen = 0.0 if got_bc else 10000.0
        return dp + dy * 0.05 + dfv * 10.0 + dlak * 0.1 + act_pen + c_pen + bc_pen, dp, dy, dfv, got_bc

    best = eval_s2(pads)
    print(f"\nextra=+{extra}f init: dp={best[1]:.1f} dy={best[2]} dfv={best[3]:.2f} got_bc={best[4]}")
    for step in [30, 15, 7, 3, 1]:
        for rnd in range(5):
            imp = False
            # Optimize r=1075..TGT+extra first (after bc spawns at r=1079 -> zero RNG break!) then all N!
            for idx in range(N - 15 - extra, N):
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
    # Full replay to Volcano!
    jp_gen.copy_to(st1013, g); sj.refresh_base()
    for b, sx, sy in pads: g.step_game(GamePad(b, sx, sy))
    for r in range(1089, 1360): g.step_game(base_l22[r])
    print(f"  => extra=+{extra}f: dp={best[1]:.5f} dy={best[2]} dfv={best[3]:.5f} got_bc={best[4]} | Volcano: L{sj.level}A{sj.area} coins={sj.coins} pos={tuple(round(v,1) for v in sj.pos)}")
    if sj.level == 22 and sj.area == 2 and sj.coins >= 91:
        print(f"  *** BOOM!! +{extra}f 91-COIN VOLCANO ENTRY LOCKED!! ***")
        json.dump({"extra": extra, "start_rel": START_S2, "tgt": TGT, "pads": pads, "dp": best[1], "coins_end": sj.coins},
                  open(f"{ROOT}/tools/old_star_opt/scout-4/v053_s2_91c_e{extra}.json", "w"))
        break
