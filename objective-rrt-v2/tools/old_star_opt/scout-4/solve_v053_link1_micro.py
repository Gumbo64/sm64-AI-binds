import os, sys, math, ctypes, json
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
def set_rng(v): ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = v
def get_obj_act(idx): return ctypes.c_int32.from_address(sj.base + jp_core.JP["gObjectPool"] + idx * 0x260 + 0x14c).value
def get_lak(): return ctypes.c_int16.from_address(sj.base + jp_core.JP["gLakituState"] + 0x5c).value

for i in range(JP_L22A1 + 383):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
    r = i - JP_L22A1
    if r == 188: st189 = jp_gen.copy(g); rng189_0 = get_rng()
    elif r == 263: t263_pos = sj.pos; t263_act = sj.action; rng263_0 = get_rng()
    elif r == 382:
        t382_pos = sj.pos; t382_yaw = sj.yaw; t382_fv = sj.fvel; t382_act = sj.action; t382_c = sj.coins; t382_lak = get_lak(); rng382_0 = get_rng()

# Step 1: Scan tiny perturbations of j1=(213, 28) and j2=(243, 3) and immediately run lk[264..382] to see dp382, c382, mri1, dd382!
cands = []
for j1_s in range(211, 217):
    for j1_e in range(225, 242, 2):
        for j2_s in range(241, 246):
            if j2_s <= j1_e: continue
            for j2_l in (1, 2, 3, 4, 5):
                jp_gen.copy_to(st189, g); sj.refresh_base()
                for r in range(189, 264):
                    p = base_l22[r]
                    b = p.button & ~0x8000
                    if (j1_s <= r < j1_e) or (j2_s <= r < j2_s + j2_l): b |= 0x8000
                    g.step_game(GamePad(b, p.stick_x, p.stick_y))
                dp263 = math.dist(sj.pos, t263_pos)
                if sj.action != t263_act or dp263 > 15.0: continue
                # Run lk[264..382] directly!
                for r in range(264, 383): g.step_game(base_l22[r])
                dp382 = math.dist(sj.pos, t382_pos)
                dd382 = (seen[get_rng()] - seen[rng382_0]) % len(seq)
                if dd382 > 30000: dd382 -= len(seq)
                if sj.coins == 9 and get_obj_act(69) == 3 and dp382 < 10.0 and dd382 != 0:
                    # Check if ANY ew in -4..+8 hits target_off in (-10, -6, 3, -57, -64, -77)!
                    for toff in (-10, -6, 3, -57, -64, -77):
                        if (toff - dd382) % 4 == 0:
                            ew = (toff - dd382) // 4
                            if -4 <= ew <= 8:
                                cands.append((ew, dp382, dp263, dd382, toff, j1_s, j1_e, j2_s, j2_l))

cands.sort(key=lambda x: (max(0, x[0]), abs(x[0]), x[1]))
print(f"Found {len(cands)} ULTRA-CLOSE (c=9, mri1=3, dp382<10u!) Link 1 candidates! Top 10:")
for c in cands[:10]:
    print(f"  ew={c[0]:+2d}f -> toff={c[4]:+3d} (dd382={c[3]:+3d}) dp382={c[1]:5.3f} dp263={c[2]:5.2f} j=({c[5]}..{c[6]}, {c[7]}+{c[8]})")

if not cands:
    # Relax dp382 < 40 and print what dd382 values exist!
    print("Relaxing to c>=8, dp263<20...")
    seen_dd = {}
    for j1_s in range(210, 217):
        for j1_e in range(220, 242, 2):
            for j2_s in range(238, 247):
                if j2_s <= j1_e: continue
                for j2_l in (1, 3, 5):
                    jp_gen.copy_to(st189, g); sj.refresh_base()
                    for r in range(189, 264):
                        p = base_l22[r]
                        b = p.button & ~0x8000
                        if (j1_s <= r < j1_e) or (j2_s <= r < j2_s + j2_l): b |= 0x8000
                        g.step_game(GamePad(b, p.stick_x, p.stick_y))
                    dp263 = math.dist(sj.pos, t263_pos)
                    if sj.action != t263_act or dp263 > 25.0: continue
                    for r in range(264, 383): g.step_game(base_l22[r])
                    dp382 = math.dist(sj.pos, t382_pos)
                    dd382 = (seen[get_rng()] - seen[rng382_0]) % len(seq)
                    if dd382 > 30000: dd382 -= len(seq)
                    if dd382 not in seen_dd or dp382 < seen_dd[dd382][0]:
                        seen_dd[dd382] = (dp382, dp263, sj.coins, get_obj_act(69), j1_s, j1_e, j2_s, j2_l)
    for dd, info in sorted(seen_dd.items(), key=lambda kv: kv[1][0])[:15]:
        print(f"  dd382={dd:+4d} (mod4={dd%4}) dp382={info[0]:6.2f} dp263={info[1]:5.2f} c={info[2]} mri1={info[3]} j=({info[4]}..{info[5]},{info[6]}+{info[7]})")
else:
    # Polish top candidate (preserving exact dd382, c=9, mri1=3, dp382 -> 0.000!)
    ew, dp382_0, dp263_0, dd382, toff, j1_s, j1_e, j2_s, j2_l = cands[0]
    target_rng382 = seq[(seen[rng382_0] + dd382) % len(seq)]
    print(f"\nPolishing TOP cand: ew={ew:+d}f toff={toff:+d} dd382={dd382:+d} dp382={dp382_0:.3f} j=({j1_s}..{j1_e},{j2_s}+{j2_l})")
    jp_gen.copy_to(st189, g); sj.refresh_base()
    pads_189 = []
    for r in range(189, 264):
        p = base_l22[r]
        b = p.button & ~0x8000
        if (j1_s <= r < j1_e) or (j2_s <= r < j2_s + j2_l): b |= 0x8000
        pads_189.append([b, p.stick_x, p.stick_y])
        g.step_game(GamePad(b, p.stick_x, p.stick_y))
    st264 = jp_gen.copy(g)
    pads_264 = [list(x) for x in lk["pads"]]

    def eval382(ps):
        jp_gen.copy_to(st264, g); sj.refresh_base()
        for b, sx, sy in ps: g.step_game(GamePad(b, sx, sy))
        dp = math.dist(sj.pos, t382_pos)
        dy = abs(s16diff(sj.yaw, t382_yaw))
        dfv = abs(sj.fvel - t382_fv)
        dlak = abs(s16diff(get_lak(), t382_lak))
        rg = get_rng()
        pen = 0.0
        if sj.action != t382_act: pen += 5000.0
        if get_obj_act(69) != 3: pen += 5000.0
        if sj.coins < 9: pen += 5000.0 * (9 - sj.coins)
        if rg != target_rng382: pen += 50000.0
        return pen + dp + 0.1 * dy + 30.0 * dfv + 0.05 * dlak, dp, dy, dfv, sj.coins, get_obj_act(69), rg

    best = eval382(pads_264)
    print(f"  Init: dp={best[1]:.5f} dy={best[2]} dfv={best[3]:.5f} c={best[4]} mri1={best[5]} rng=0x{best[6]:04x}")
    for step in (16, 8, 4, 2, 1):
        for _ in range(3):
            imp = False
            for i in range(len(pads_264)):
                for ch in (1, 2):
                    orig = pads_264[i][ch]
                    for d in (step, -step):
                        nv = max(-127, min(127, orig + d))
                        if nv == orig: continue
                        pads_264[i][ch] = nv
                        res = eval382(pads_264)
                        if res[0] < best[0] - 1e-6:
                            best = res; orig = nv; imp = True
                        else:
                            pads_264[i][ch] = orig
            if not imp: break
        print(f"  step={step:2d}: dp={best[1]:.5f} dy={best[2]} dfv={best[3]:.5f} c={best[4]} mri1={best[5]} rng=0x{best[6]:04x}")

    pads_189_382 = pads_189 + pads_264
    jp_gen.copy_to(st189, g); sj.refresh_base()
    set_rng(seq[(seen[rng189_0] + 4 * ew) % len(seq)])
    c495 = c642 = c1090 = 0; mri2 = -1
    for r in range(189, 1360):
        g.step_game(GamePad(*pads_189_382[r - 189]) if r <= 382 else base_l22[r])
        if r == 495: c495 = sj.coins
        elif r == 642: c642 = sj.coins
        elif r == 978: mri2 = get_obj_act(28)
        elif r == 1090: c1090 = sj.coins
    print(f"  VERIFY ew={ew:+d}f: c495={c495} c642={c642} mri2@978={mri2} c1090={c1090} c1359={sj.coins} L{sj.level}A{sj.area}")
    if sj.level == 22 and sj.area == 2 and sj.coins >= 87 and mri2 == 3 and c1090 >= 71:
        out_path = f"{ROOT}/tools/old_star_opt/scout-4/v053_link1_87c_mri2dead.json"
        json.dump({"extra_walk": ew, "dd382": dd382, "toff": toff, "pads_189_382": pads_189_382, "dp382": best[1], "dy382": best[2], "dfv382": best[3]}, open(out_path, "w"))
        print(f"*** BANKED EXACT LINK 1 (ew={ew:+d}f, 87c + mri2==3, c1090={c1090}) -> {out_path}!! ***")
