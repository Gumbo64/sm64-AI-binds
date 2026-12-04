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
for i in range(JP_L22A1 + 495):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
st495 = jp_gen.copy(g)

# === PART 1: Shift existing shell jumps in r=496..615 by d in [-3..+3] (MOVING the jump, NOT deleting it!) ===
# Jumps in r=496..620: (515,515), (536,537), (556,556), (581,581), (598,598), (612,619)
jlist = [(515,515), (536,537), (556,556), (581,581), (598,598)]
print("=== PART 1: SHIFT SHELL JUMPS IN r=515..598 BY ±1..3f FOR c642>=37 (+0f!) ===")
# Also test pairs of jump shifts!
def apply_shifts(shifts):
    # shifts: dict of j_idx -> delta
    mod_a = {}
    for ji, d in shifts.items():
        if d == 0: continue
        s, e = jlist[ji]
        for r in range(s, e + 1): mod_a[r] = False
        for r in range(s + d, e + d + 1): mod_a[r] = True
    return mod_a

hits_c37 = []
seen_rng = set()
# Single shifts + pairs of shifts!
shift_cands = []
for i in range(len(jlist)):
    for d in [-3, -2, -1, 1, 2, 3]:
        shift_cands.append({i: d})
for i in range(len(jlist)):
    for j in range(i + 1, len(jlist)):
        for d1 in [-2, -1, 1, 2]:
            for d2 in [-2, -1, 1, 2]:
                shift_cands.append({i: d1, j: d2})

for sh in shift_cands:
    mod_a = apply_shifts(sh)
    jp_gen.copy_to(st495, g); sj.refresh_base()
    for r in range(495, 643):
        o = base_l22[r]
        if r in mod_a:
            b = (o.button | 0x8000) if mod_a[r] else (o.button & ~0x8000)
            g.step_game(GamePad(b, o.stick_x, o.stick_y))
        else:
            g.step_game(o)
    rng632 = ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value
    seen_rng.add(rng632)
    if sj.coins >= 37 and (sj.action & 0xfff) in (0x446, 0x89a):
        # Continue to Volcano to see if it ALREADY enters cleanly with 87..92 coins!!
        mri2 = 0
        for r in range(643, 1360):
            g.step_game(base_l22[r])
            if r == 978:
                o28 = sj.base + jp_core.JP["gObjectPool"] + 28 * 0x260
                mri2 = ctypes.c_int32.from_address(o28 + 0x14c).value
        hits_c37.append((sj.level == 22 and sj.area == 2, sj.coins, mri2, sh, tuple(round(v,1) for v in sj.pos)))
        if sj.level == 22 and sj.area == 2:
            print(f"  *** CLEAN +0f VOLCANO WITH c642>=37!! coins={sj.coins} mri2={mri2} sh={sh} ***")
hits_c37.sort(reverse=True, key=lambda x: (x[0], x[1], x[2]))
print(f"Tested {len(shift_cands)} jump shifts -> {len(seen_rng)} unique rng@642 | c642>=37 hits: {len(hits_c37)}")
for h in hits_c37[:8]: print(" ", h)

# === PART 2: Lock Patch E onto US[1182] (27 FULL GROUND FRAMES on y=307 island!) for extra = +8, +10, +12! ===
TGT = 1182
us_gen = SM64GameGenerator.from_file(jp_core.US_ROM)
gu = us_gen.create_game(); su = jp_core.FastState(gu, jp_core.US)
for i in range(US_L22A1 + TGT + 1): gu.step_game(pus[i])
t_pos = su.pos; t_yaw = su.yaw; t_fv = su.fvel; t_act = su.action
t_lak = ctypes.c_int16.from_address(su.base + jp_core.US["gLakituState"] + 0x5c).value
print(f"\nTarget US[{TGT}]: pos={tuple(round(v,2) for v in t_pos)} yaw={t_yaw} fv={t_fv:.3f} act={t_act:#x} lak={t_lak} us_c={su.coins}")

jp_gen.copy_to(st495, g); sj.refresh_base()
for r in range(495, 1070): g.step_game(base_l22[r])
st1070 = jp_gen.copy(g)
c1069 = sj.coins

def solve_1182(extra):
    N = (TGT + extra) - 1070 + 1
    # Warm start: jump r=1086..1090 (grab bc88!), surf north-west at ang=300..315, hop onto y=307 at r_hop, then replay US[1155..1182]!
    best_ws = None
    for r_hop_off in [42, 45, 48]:
        r_hop = (TGT + extra) - r_hop_off
        for ang in [295, 305, 315]:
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
                elif r >= TGT + extra - 1 and (o.button & 0x8000): b |= 0x8000
                if 1105 <= r < r_hop + 18: sx, sy = sx0, sy0
                elif r >= r_hop + 18: sx, sy = o.stick_x, o.stick_y
                else: sx, sy = base_l22[r].stick_x, base_l22[r].stick_y
                pads.append([b, sx, sy])
                g.step_game(GamePad(b, sx, sy))
            if sj.coins >= c1069 + 5 and abs(sj.pos[1] - t_pos[1]) < 40.0:
                dp = math.hypot(sj.pos[0]-t_pos[0], sj.pos[2]-t_pos[2])
                if best_ws is None or (sj.coins, -dp) > (best_ws[0], -best_ws[1]):
                    best_ws = (sj.coins, dp, r_hop_off, ang, pads)
    if not best_ws:
        print(f"extra=+{extra:2d}f: no warm start")
        return False
    print(f"extra=+{extra:2d}f: warm start c={best_ws[0]} dp={best_ws[1]:.1f} hop={best_ws[2]} ang={best_ws[3]}")
    pads = best_ws[4]
    def eval_p(pads):
        jp_gen.copy_to(st1070, g); sj.refresh_base()
        for b, sx, sy in pads: g.step_game(GamePad(b, sx, sy))
        p = sj.pos
        dp = math.sqrt((p[0]-t_pos[0])**2 + (p[1]-t_pos[1])**2 + (p[2]-t_pos[2])**2)
        dy = abs(s16diff(sj.yaw, t_yaw))
        dfv = abs(sj.fvel - t_fv)
        lak = ctypes.c_int16.from_address(sj.base + jp_core.JP["gLakituState"] + 0x5c).value
        dlak = abs(s16diff(lak, t_lak))
        act_pen = 0.0 if (sj.action & 0xfff) == (t_act & 0xfff) else 5000.0
        # Need c1069 + 5 (bc88) + 8 (ring) = c1069 + 13 = 83!
        c_pen = 0.0 if sj.coins >= c1069 + 13 else 400.0 * (c1069 + 13 - sj.coins)
        return dp + dy * 0.05 + dfv * 10.0 + dlak * 0.1 + act_pen + c_pen, dp, dy, dfv, dlak, sj.coins
    best = eval_p(pads)
    for step in [30, 15, 7, 3, 1]:
        for rnd in range(4):
            imp = False
            for idx in range(30, N): # optimize r=1100..TGT+extra (keep bc88 grab intact!)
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
    print(f"  => extra=+{extra:2d}f: dp={best[1]:.4f} dy={best[2]} dfv={best[3]:.4f} c1182={best[5]} | Volcano: L{sj.level}A{sj.area} coins={sj.coins} pos={tuple(round(v,1) for v in sj.pos)}")
    if sj.level == 22 and sj.area == 2 and sj.coins >= 91:
        json.dump({"extra": extra, "start_rel": 1070, "tgt": TGT, "pads": pads, "dp": best[1], "coins_end": sj.coins},
                  open(f"{ROOT}/tools/old_star_opt/scout-4/v053_patch_e_1182_e{extra}.json", "w"))
        return True
    return False

for ex in [10, 12, 14]:
    if solve_1182(ex):
        break
