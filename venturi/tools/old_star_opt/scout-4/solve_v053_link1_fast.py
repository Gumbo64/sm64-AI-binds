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

base_l22 = []
for r in range(1360):
    if 264 <= r <= 382: base_l22.append(GamePad(*lk["pads"][r - 264]))
    elif 685 <= r <= 708: base_l22.append(GamePad(*pab["pads_b"][r - 685]))
    else: base_l22.append(pus[US_L22A1 + r])

def s16diff(a, b):
    d = (a - b) & 0xffff
    return d - 65536 if d >= 32768 else d

def lfsr_next(r):
    if r == 0x560a: r = 0
    s0 = ((r & 0xff) << 8) ^ r
    r = ((s0 & 0xff) << 8) | ((s0 & 0xff00) >> 8)
    s0 = ((s0 & 0xff) << 1) ^ r
    s1 = (s0 >> 1) ^ 0xff80
    if (s0 & 1) == 0: r = 0 if s1 == 0xaa55 else (s1 ^ 0x1ff4)
    else: r = s1 ^ 0x8180
    return r & 0xffff

seq = []; seen = {}; r = 0
while r not in seen:
    seen[r] = len(seq); seq.append(r); r = lfsr_next(r)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)

def get_rng(): return ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value
def get_obj_act(idx): return ctypes.c_int32.from_address(sj.base + jp_core.JP["gObjectPool"] + idx * 0x260 + 0x14c).value
def get_lak(): return ctypes.c_int16.from_address(sj.base + jp_core.JP["gLakituState"] + 0x5c).value

for i in range(JP_L22A1 + 264):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
    if i == JP_L22A1 + 188: st189 = jp_gen.copy(g); rng189_0 = get_rng()
t_pos = sj.pos; t_yaw = sj.yaw; t_fv = sj.fvel; t_act = sj.action; t_lak = get_lak(); rng263_0 = get_rng()
dlfsr_0 = (seen[rng263_0] - seen[rng189_0]) % len(seq)

# Quick scan of j1_s in 209..217, j1_l in 12..30, j2_s in 237..246, j2_l in 1..6 for ANY dlfsr_diff in (-10, -6, -14, -18, -22, -26, -30, -34, +3, -1, -5, -9, -13, -17, -21, -25) with dp < 30u!
print("=== Step 1: Find closest (dp<30u) jump combo on r=189..263 for off=-10/-6/+3 (with minimal L6A3 walk) ===")
best_cands = []
for j1_s in range(209, 218):
    for j1_l in range(10, 31, 2):
        for j2_s in range(237, 247):
            if j2_s < j1_s + j1_l + 1: continue
            for j2_l in (1, 3, 5):
                jp_gen.copy_to(st189, g); sj.refresh_base()
                for r in range(189, 264):
                    p = base_l22[r]
                    b = p.button & ~0x8000
                    if (j1_s <= r < j1_s + j1_l) or (j2_s <= r < j2_s + j2_l): b |= 0x8000
                    g.step_game(GamePad(b, p.stick_x, p.stick_y))
                dp = math.dist(sj.pos, t_pos)
                if sj.action == t_act and dp < 25:
                    dd = ((seen[get_rng()] - seen[rng189_0]) % len(seq)) - dlfsr_0
                    # Check if we can reach off in (-10, -6, 3) using hub_off = 4 * extra_walk (extra_walk in -3..+8)
                    for target_off in (-10, -6, 3):
                        need_hub = target_off - dd
                        if need_hub % 4 == 0:
                            ew = need_hub // 4
                            if -3 <= ew <= 8:
                                best_cands.append((abs(ew), ew, target_off, dp, abs(sj.fvel - t_fv), dd, j1_s, j1_l, j2_s, j2_l))

best_cands.sort(key=lambda x: (x[1], x[3]))
print(f"Found {len(best_cands)} close (dp<25u) combos! Top 10:")
for c in best_cands[:10]:
    print(f"  extra_walk={c[1]:+2d}f -> target_off={c[2]:+3d} (dd={c[5]:+3d}) dp={c[3]:5.2f} dfv={c[4]:.2f} j=({c[6]}+{c[7]}, {c[8]}+{c[9]})")

if best_cands:
    # Polish the best candidate (smallest extra_walk >= 0, or smallest dp!) to dp < 0.01u at JP[263]!
    cand = best_cands[0]
    _, ew, target_off, _, _, dd, j1_s, j1_l, j2_s, j2_l = cand
    target_rng263 = seq[(seen[rng189_0] + dlfsr_0 + dd) % len(seq)]
    print(f"\nPolishing top cand: extra_walk={ew:+d}f target_off={target_off:+d} dd={dd:+d} j=({j1_s}+{j1_l},{j2_s}+{j2_l}) rng263=0x{target_rng263:04x}")
    pads = []
    for r in range(189, 264):
        p = base_l22[r]
        b = p.button & ~0x8000
        if (j1_s <= r < j1_s + j1_l) or (j2_s <= r < j2_s + j2_l): b |= 0x8000
        pads.append([b, p.stick_x, p.stick_y])

    def eval_p(ps):
        jp_gen.copy_to(st189, g); sj.refresh_base()
        for b, sx, sy in ps: g.step_game(GamePad(b, sx, sy))
        dp = math.dist(sj.pos, t_pos)
        dy = abs(s16diff(sj.yaw, t_yaw))
        dfv = abs(sj.fvel - t_fv)
        dlak = abs(s16diff(get_lak(), t_lak))
        rg = get_rng()
        pen = (5000.0 if sj.action != t_act else 0.0) + (50000.0 if rg != target_rng263 else 0.0)
        return pen + dp + 0.1 * dy + 30.0 * dfv + 0.05 * dlak, dp, dy, dfv, dlak, rg, sj.action == t_act

    best = eval_p(pads)
    N = len(pads)
    for step in (32, 16, 8, 4, 2, 1):
        for _ in range(4):
            imp = False
            for i in range(N):
                for ch in (1, 2):
                    orig = pads[i][ch]
                    for d in (step, -step):
                        nv = max(-127, min(127, orig + d))
                        if nv == orig: continue
                        pads[i][ch] = nv
                        res = eval_p(pads)
                        if res[0] < best[0] - 1e-6:
                            best = res; orig = nv; imp = True
                        else:
                            pads[i][ch] = orig
            if not imp: break
        print(f"  step={step:2d}: dp={best[1]:.5f} dy={best[2]} dfv={best[3]:.5f} dlak={best[4]} rng=0x{best[5]:04x} act={best[6]}")

    # Verify with simulated hub_off = 4*ew!
    jp_gen.copy_to(st189, g); sj.refresh_base()
    # Adjust st189 rng by +4*ew
    ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = seq[(seen[rng189_0] + 4 * ew) % len(seq)]
    for r in range(189, 1360):
        if r <= 263:
            b, sx, sy = pads[r - 189]
            g.step_game(GamePad(b, sx, sy))
        else:
            g.step_game(base_l22[r])
        if r in (263, 382, 495, 642, 708, 978, 1090, 1185, 1359):
            print(f"  VERIFY r={r:4d}: L{sj.level}A{sj.area} c={sj.coins:2d} mri2={get_obj_act(28)} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})")
    if sj.level == 22 and sj.area == 2 and sj.coins >= 87:
        out = {"r_start": 189, "r_end": 263, "pads": pads, "extra_walk": ew, "target_off": target_off, "dd": dd, "dp": best[1], "dy": best[2], "dfv": best[3]}
        out_path = f"{ROOT}/tools/old_star_opt/scout-4/v053_link1_r189_exact.json"
        json.dump(out, open(out_path, "w"))
        print(f"*** SAVED {out_path}!! ***")
