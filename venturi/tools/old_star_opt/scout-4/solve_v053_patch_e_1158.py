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

TGT = 1158 # Right after landing on y=307 island, STILL heading NORTH (yaw ~ 689, fv ~ 64.0)!!
us_gen = SM64GameGenerator.from_file(jp_core.US_ROM)
gu = us_gen.create_game(); su = jp_core.FastState(gu, jp_core.US)
for i in range(US_L22A1 + TGT + 1): gu.step_game(pus[i])
t_pos = su.pos; t_yaw = su.yaw; t_fv = su.fvel; t_act = su.action
t_lak = ctypes.c_int16.from_address(su.base + jp_core.US["gLakituState"] + 0x5c).value
print(f"Target US[{TGT}]: pos={tuple(round(v,2) for v in t_pos)} yaw={t_yaw} fv={t_fv:.3f} act={t_act:#x} lak={t_lak}")

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_L22A1 + 1070):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
st1070 = jp_gen.copy(g)
c1069 = sj.coins

def solve_1158(extra):
    N = (TGT + extra) - 1070 + 1
    best_ws = None
    for r_hop_off in [19, 21, 23, 25]:
        r_hop = (TGT + extra) - r_hop_off
        for ang in range(275, 330, 5):
            sx0 = int(round(127 * math.cos(ang * math.pi / 180)))
            sy0 = int(round(127 * math.sin(ang * math.pi / 180)))
            jp_gen.copy_to(st1070, g); sj.refresh_base()
            pads = []
            for i in range(N):
                r = 1070 + i
                u_idx = r - extra if r >= r_hop else min(r, TGT)
                o = base_l22[u_idx]
                b = o.button & ~0x8000
                if 1086 <= r <= 1090: b |= 0x8000
                elif r_hop <= r <= r_hop + 7: b |= 0x8000
                if 1105 <= r <= TGT + extra:
                    sx, sy = sx0, sy0
                else:
                    sx, sy = base_l22[r].stick_x, base_l22[r].stick_y
                pads.append([b, sx, sy])
                g.step_game(GamePad(b, sx, sy))
            if sj.coins >= c1069 + 5 and abs(sj.pos[1] - 307.0) < 5.0 and (sj.action & 0xfff) == 0x446:
                dp = math.hypot(sj.pos[0]-t_pos[0], sj.pos[2]-t_pos[2])
                dy = abs(s16diff(sj.yaw, t_yaw))
                score = dp + dy * 0.05
                if best_ws is None or score < best_ws[0]:
                    best_ws = (score, dp, dy, r_hop_off, ang, sj.fvel, pads)
    if not best_ws:
        print(f"extra=+{extra:2d}f: no warm start")
        return False
    print(f"extra=+{extra:2d}f: warm start dp={best_ws[1]:.1f} dy={best_ws[2]} hop={best_ws[3]} ang={best_ws[4]} fv={best_ws[5]:.1f}")
    pads = best_ws[6]
    def eval_p(pads):
        jp_gen.copy_to(st1070, g); sj.refresh_base()
        for b, sx, sy in pads: g.step_game(GamePad(b, sx, sy))
        got_bc = (sj.coins >= c1069 + 5)
        p = sj.pos
        dp = math.sqrt((p[0]-t_pos[0])**2 + (p[1]-t_pos[1])**2 + (p[2]-t_pos[2])**2)
        dy = abs(s16diff(sj.yaw, t_yaw))
        dfv = abs(sj.fvel - t_fv)
        lak = ctypes.c_int16.from_address(sj.base + jp_core.JP["gLakituState"] + 0x5c).value
        dlak = abs(s16diff(lak, t_lak))
        act_pen = 0.0 if (sj.action & 0xfff) == (t_act & 0xfff) else 5000.0
        y_pen = 2000.0 if abs(p[1] - 307.0) > 5.0 else 0.0
        bc_pen = 0.0 if got_bc else 10000.0
        return dp + dy * 0.05 + dfv * 10.0 + dlak * 0.1 + act_pen + y_pen + bc_pen, dp, dy, dfv, dlak, sj.coins, got_bc
    best = eval_p(pads)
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
                        res = eval_p(pads)
                        if res[0] < best[0] - 1e-6:
                            best = res; orig = nv; imp = True
                        else:
                            pads[idx][ci] = orig
            if not imp: break
    jp_gen.copy_to(st1070, g); sj.refresh_base()
    for b, sx, sy in pads: g.step_game(GamePad(b, sx, sy))
    for r in range(TGT + 1, 1360): g.step_game(base_l22[r])
    print(f"  => extra=+{extra:2d}f: dp={best[1]:.4f} dy={best[2]} dfv={best[3]:.4f} dlak={best[4]} | Volcano: L{sj.level}A{sj.area} coins={sj.coins} pos={tuple(round(v,1) for v in sj.pos)}")
    if sj.level == 22 and sj.area == 2 and sj.coins >= 91:
        json.dump({"extra": extra, "start_rel": 1070, "tgt": TGT, "pads": pads, "dp": best[1], "coins_end": sj.coins},
                  open(f"{ROOT}/tools/old_star_opt/scout-4/v053_patch_e_1158_e{extra}.json", "w"))
        return True
    return False

for ex in [10, 12, 14, 16]:
    if solve_1158(ex):
        break
