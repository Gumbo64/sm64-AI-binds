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

TGT = 1136
jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_L22A1 + TGT + 1):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
t_pos = sj.pos; t_yaw = sj.yaw; t_fv = sj.fvel; t_act = sj.action
t_lak = ctypes.c_int16.from_address(sj.base + jp_core.JP["gLakituState"] + 0x5c).value
print(f"Target JP[{TGT}]: pos={tuple(round(v,2) for v in t_pos)} yaw={t_yaw} fv={t_fv:.3f} act={t_act:#x} lak={t_lak}")

# Advance to r=1096 with ops=[('shift', 1058, 1065, 1059, 1063)] (ALREADY grabbed +5 Blue Coin -> c=75!)
g2 = jp_gen.create_game(); sj2 = jp_core.FastState(g2, jp_core.JP)
for i in range(JP_L22A1 + 1096):
    if i < JP_L22A1: g2.step_game(p53[i])
    else:
        r = i - JP_L22A1
        o = base_l22[r]
        if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
        g2.step_game(o)
st1096 = jp_gen.copy(g2)
print(f"At r=1095 end: c={sj2.coins} pos={tuple(round(v,2) for v in sj2.pos)} yaw={sj2.yaw} fv={sj2.fvel:.3f} act={sj2.action:#x}")

# Check where Mario lands on lava from st1096 using base_l22[1096..1120]!
for r in range(1096, 1118):
    g2.step_game(base_l22[r])
    if (sj2.action & 0xfff) == 0x446 or r in (1108, 1110, 1112, 1114):
        print(f"  r={r}: y={sj2.pos[1]:5.1f} pos=({sj2.pos[0]:6.1f},{sj2.pos[2]:7.1f}) fv={sj2.fvel:5.2f} act={sj2.action:#x}")

# Now test extra = +2, +3, +4, +5, +6 locking JP[1136] (with US-style 7f lava hop at r_hop = TGT+extra-23, AND trying r_hop-1..+2!)
for extra in [3, 4, 5, 6]:
    N = (TGT + extra) - 1096 + 1
    best_hop = None
    for dh in [-2, -1, 0, 1, 2]:
        r_hop = (TGT + extra) - 23 + dh
        pads = []
        for i in range(N):
            r = 1096 + i
            u_idx = max(1096, min(TGT, r - extra))
            o = base_l22[u_idx]
            b = o.button & ~0x8000
            if r_hop <= r <= r_hop + 6: b |= 0x8000
            pads.append([b, o.stick_x, o.stick_y])
        jp_gen.copy_to(st1096, g2); sj2.refresh_base()
        for b, sx, sy in pads: g2.step_game(GamePad(b, sx, sy))
        if (sj2.action & 0xfff) == 0x446:
            dp = math.sqrt(sum((a-b)**2 for a,b in zip(sj2.pos, t_pos)))
            dfv = abs(sj2.fvel - t_fv)
            sc = dp + dfv * 20.0
            if best_hop is None or sc < best_hop[0]:
                best_hop = (sc, dp, dfv, r_hop, pads)
    if not best_hop:
        print(f"extra=+{extra}f: no landing on lava at TGT+extra")
        continue
    print(f"\nextra=+{extra}f warm: dp={best_hop[1]:.1f} dfv={best_hop[2]:.2f} r_hop={best_hop[3]}")
    pads = best_hop[4]
    def eval_tail(pads):
        jp_gen.copy_to(st1096, g2); sj2.refresh_base()
        for b, sx, sy in pads: g2.step_game(GamePad(b, sx, sy))
        p = sj2.pos
        dp = math.sqrt((p[0]-t_pos[0])**2 + (p[1]-t_pos[1])**2 + (p[2]-t_pos[2])**2)
        dy = abs(s16diff(sj2.yaw, t_yaw))
        dfv = abs(sj2.fvel - t_fv)
        lak = ctypes.c_int16.from_address(sj2.base + jp_core.JP["gLakituState"] + 0x5c).value
        dlak = abs(s16diff(lak, t_lak))
        act_pen = 0.0 if (sj2.action & 0xfff) == (t_act & 0xfff) else 5000.0
        return dp + dy * 0.05 + dfv * 15.0 + dlak * 0.1 + act_pen, dp, dy, dfv, dlak
    best = eval_tail(pads)
    for step in [30, 15, 7, 3, 1]:
        for rnd in range(5):
            imp = False
            for idx in range(N):
                for ci in (1, 2):
                    orig = pads[idx][ci]
                    for delta in (step, -step):
                        nv = max(-128, min(127, orig + delta))
                        if nv == orig: continue
                        pads[idx][ci] = nv
                        res = eval_tail(pads)
                        if res[0] < best[0] - 1e-6:
                            best = res; orig = nv; imp = True
                        else:
                            pads[idx][ci] = orig
            if not imp: break
    # Replay to Volcano!
    jp_gen.copy_to(st1096, g2); sj2.refresh_base()
    for b, sx, sy in pads: g2.step_game(GamePad(b, sx, sy))
    for r in range(TGT + 1, 1360): g2.step_game(base_l22[r])
    print(f"  => extra=+{extra}f: dp={best[1]:.5f} dy={best[2]} dfv={best[3]:.5f} | Volcano: L{sj2.level}A{sj2.area} coins={sj2.coins} pos={tuple(round(v,1) for v in sj2.pos)}")
    if sj2.level == 22 and sj2.area == 2 and sj2.coins >= 91:
        print(f"  *** BOOM!! +{extra}f 91-COIN VOLCANO ENTRY LOCKED!! ***")
        json.dump({"extra": extra, "start_rel": 1096, "tgt": TGT, "pads": pads, "dp": best[1], "coins_end": sj2.coins},
                  open(f"{ROOT}/tools/old_star_opt/scout-4/v053_s2_91c_e{extra}.json", "w"))
        break
