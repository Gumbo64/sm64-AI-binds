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
for i in range(JP_L22A1 + 496):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
st496 = jp_gen.copy(g)

# === PART 1: Find a tiny 1-frame nudge in r=496..634 that gives c642 >= 37 (5/5 from obj[76]!) while keeping US[645] close! ===
# First get base pos at r=642
for r in range(496, 643): g.step_game(base_l22[r])
p642_base = sj.pos
print(f"Base r=642: c={sj.coins} pos={tuple(round(v,2) for v in p642_base)}")

hits_642 = []
for rn in range(496, 635):
    o = base_l22[rn]
    for dsx, dsy in [(1,0),(-1,0),(0,1),(0,-1),(2,0),(-2,0),(0,2),(0,-2)]:
        nx = max(-128, min(127, o.stick_x + dsx)); ny = max(-128, min(127, o.stick_y + dsy))
        if nx == o.stick_x and ny == o.stick_y: continue
        jp_gen.copy_to(st496, g); sj.refresh_base()
        for r in range(496, 643):
            p = GamePad(o.button, nx, ny) if r == rn else base_l22[r]
            g.step_game(p)
        if sj.coins >= 37:
            dp = math.sqrt(sum((a-b)**2 for a,b in zip(sj.pos, p642_base)))
            if dp < 50.0:
                hits_642.append((dp, -sj.coins, rn, dsx, dsy))
hits_642.sort()
print(f"Found {len(hits_642)} tiny nudges in r=496..634 giving c642 >= 37 (dp < 50u)! Top 10:")
for h in hits_642[:10]:
    print(f"  dp={h[0]:.3f} c={-h[1]} rn={h[2]} d=({h[3]:+d},{h[4]:+d})")

# === PART 2: Test Patch E WITH the US-style shell hop (A pressed 23..17 frames before TGT+extra -> fv=68.756!) ===
TGT = 1136
us_gen = SM64GameGenerator.from_file(jp_core.US_ROM)
gu = us_gen.create_game(); su = jp_core.FastState(gu, jp_core.US)
for i in range(US_L22A1 + TGT + 1): gu.step_game(pus[i])
t_pos = su.pos; t_yaw = su.yaw; t_fv = su.fvel; t_act = su.action
t_lak = ctypes.c_int16.from_address(su.base + jp_core.US["gLakituState"] + 0x5c).value

jp_gen.copy_to(st496, g); sj.refresh_base()
for r in range(496, 1070): g.step_game(base_l22[r])
st1070 = jp_gen.copy(g)
c1069 = sj.coins

print("\n=== TEST PATCH E WITH AIR HOP (fv=68.8!) FOR extra = +6, +8, +10 ===")
for extra in [6, 8, 10]:
    N = (TGT + extra) - 1070 + 1
    hop_r = (TGT + extra) - 23 # mirrors US r=1113..1119 -> lands on lava at TGT+extra with fv~68.8!
    best_a = None
    for ang in range(255, 345, 10):
        sx0 = int(round(127 * math.cos(ang * math.pi / 180)))
        sy0 = int(round(127 * math.sin(ang * math.pi / 180)))
        jp_gen.copy_to(st1070, g); sj.refresh_base()
        pads = []
        for i in range(N):
            r = 1070 + i
            o = base_l22[min(r, TGT)]
            b = o.button & ~0x8000
            if 1086 <= r <= 1090: b |= 0x8000
            elif hop_r <= r <= hop_r + 6: b |= 0x8000
            if r >= 1106: sx, sy = sx0, sy0
            else: sx, sy = o.stick_x, o.stick_y
            pads.append([b, sx, sy])
            g.step_game(GamePad(b, sx, sy))
        if sj.coins >= c1069 + 5 and (sj.action & 0xfff) == 0x446:
            dp = math.hypot(sj.pos[0]-t_pos[0], sj.pos[2]-t_pos[2])
            if best_a is None or dp < best_a[0]:
                best_a = (dp, ang, sj.fvel, pads)
    if not best_a:
        print(f"  extra=+{extra}: no air-hop warm start")
        continue
    print(f"  extra=+{extra}: warm start dp={best_a[0]:.1f} ang={best_a[1]} fv={best_a[2]:.2f} (tgt={t_fv:.2f})")
    pads = best_a[3]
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
        return dp + dy * 0.05 + dfv * 10.0 + dlak * 0.1 + act_pen + bc_pen, dp, dy, dfv, dlak, sj.coins, got_bc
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
                  open(f"{ROOT}/tools/old_star_opt/scout-4/v053_patch_e_hop_e{extra}.json", "w"))
        break
