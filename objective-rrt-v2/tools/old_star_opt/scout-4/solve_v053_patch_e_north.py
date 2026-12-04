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

us_gen = SM64GameGenerator.from_file(jp_core.US_ROM)
gu = us_gen.create_game(); su = jp_core.FastState(gu, jp_core.US)
TGT = 1170
for i in range(US_L22A1 + TGT + 1): gu.step_game(pus[i])
t_pos = su.pos; t_yaw = su.yaw; t_fv = su.fvel; t_act = su.action
t_lak = ctypes.c_int16.from_address(su.base + jp_core.US["gLakituState"] + 0x5c).value

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_L22A1 + 1070):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
st1070 = jp_gen.copy(g)
c1069 = sj.coins

# First: find a clean full-speed northbound jump through (6672, 535, -3067) at r=1086..1094!
# Remember: Mario comes from WEST (+x) at r=1078..1085, turns NORTH (yaw ~ 0) on Mr.I #2 platform, and jumps!
# Print US yaw & stick at r=1078..1092 so we know stick->world direction!
print("=== US r=1078..1095 yaw/pos/stick ===")
jp_gen.copy_to(st1070, g); sj.refresh_base()
for r in range(1070, 1096):
    o = base_l22[r]; g.step_game(o)
    if r >= 1078:
        print(f"  r={r}: pos=({sj.pos[0]:6.1f},{sj.pos[1]:5.1f},{sj.pos[2]:7.1f}) yaw={sj.yaw:6d} fv={sj.fvel:4.1f} btn={o.button:#x} st=({o.stick_x:4d},{o.stick_y:4d})")

# Test delaying the north turn by d_turn frames (keep r=1084 stick `(118,-16)` for 1..5 extra frames, then turn north & jump!)
print("\n=== SCAN DELAYED NORTH TURN + JUMP THROUGH bc88 (6672, 535, -3067) ===")
best_seed = None
for d_turn in range(0, 6):
    for rj in range(1086, 1093):
        jp_gen.copy_to(st1070, g); sj.refresh_base()
        pads = []
        got_bc = False; r_got = None
        for r in range(1070, TGT + 1):
            o = base_l22[r]
            b = o.button & ~0x8000
            if rj <= r <= rj + 4: b |= 0x8000
            elif r >= 1110 and (o.button & 0x8000): b |= 0x8000
            if 1082 <= r < 1082 + d_turn:
                # Keep going east (+x) like r=1084!
                sx, sy = 120, -16
            elif 1082 + d_turn <= r <= 1088 + d_turn and r < rj:
                # Turn north like US r=1086..1088!
                src_r = min(1088, r - d_turn)
                sx, sy = base_l22[src_r].stick_x, base_l22[src_r].stick_y
            else:
                sx, sy = o.stick_x, o.stick_y
            pads.append([b, sx, sy])
            g.step_game(GamePad(b, sx, sy))
            if not got_bc and sj.coins >= c1069 + 5:
                got_bc = True; r_got = r
        p = sj.pos
        dp = math.sqrt((p[0]-t_pos[0])**2 + (p[1]-t_pos[1])**2 + (p[2]-t_pos[2])**2)
        if got_bc:
            print(f"  d_turn={d_turn} rj={rj}: GOT BC@r={r_got}! r1170 dp={dp:6.1f} pos={tuple(round(v,1) for v in p)} act={sj.action:#x} fv={sj.fvel:.1f}")
            if best_seed is None or dp < best_seed[0]:
                best_seed = (dp, d_turn, rj, pads)

if best_seed:
    print(f"\nBest warm start: dp={best_seed[0]:.1f} d_turn={best_seed[1]} rj={best_seed[2]} -> optimizing r=1070..1170!")
    pads = [list(x) for x in best_seed[3]]
    N = len(pads)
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
        bc_pen = 0.0 if got_bc else 10000.0
        return dp + dy * 0.05 + dfv * 10.0 + dlak * 0.1 + act_pen + bc_pen, dp, dy, dfv, dlak, sj.coins, got_bc, sj.action

    best = eval_p(pads)
    t0 = time.time()
    for step in [30, 15, 7, 3, 1]:
        for rnd in range(4):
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
        print(f"  step={step:2d} ({time.time()-t0:.1f}s): dp={best[1]:.4f} dy={best[2]} dfv={best[3]:.4f} c={best[5]} got_bc={best[6]} act={best[7]:#x}")
    jp_gen.copy_to(st1070, g); sj.refresh_base()
    for b, sx, sy in pads: g.step_game(GamePad(b, sx, sy))
    for r in range(TGT + 1, 1360): g.step_game(base_l22[r])
    print(f"FINAL REPLAY -> r=1359: L{sj.level}A{sj.area} coins={sj.coins} pos={tuple(round(v,1) for v in sj.pos)}")
    json.dump({"start_rel": 1070, "tgt": TGT, "pads": pads, "dp": best[1], "coins_end": sj.coins},
              open(f"{ROOT}/tools/old_star_opt/scout-4/v053_patch_e_north.json", "w"))
