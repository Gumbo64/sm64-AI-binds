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

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)

def get_rng(): return ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value
def set_rng(v): ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = v
def get_obj_act(idx): return ctypes.c_int32.from_address(sj.base + jp_core.JP["gObjectPool"] + idx * 0x260 + 0x14c).value

# Run to r=189 and r=263
for i in range(JP_L22A1 + 264):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
    r = i - JP_L22A1
    if r == 188: st189 = jp_gen.copy(g)
    elif r == 263:
        st263 = jp_gen.copy(g)
        t263_pos = sj.pos; t263_yaw = sj.yaw; t263_fv = sj.fvel; t263_act = sj.action; t263_rng = get_rng()

print(f"Target JP[263]: act=0x{t263_act:x} pos={t263_pos} fv={t263_fv:.2f} rng=0x{t263_rng:04x}")

# Check A-frames in base_l22[189..263]
af = [r for r in range(189, 264) if base_l22[r].button & 0x8000]
print(f"base_l22[189..263] A-frames: {af}")

# Scan jump-1 (start 209..220, len 1..15) and jump-2 (start 236..250, len 1..8) on r=189..263!
# Keep ONLY states that reach JP[263] within dp<200u, same_act, and collect unique rng@263!
uniq = {}
for j1_s in range(209, 219):
    for j1_l in (1, 5, 10, 18, 25, 28):
        for j2_s in range(237, 250):
            for j2_l in (1, 4, 8):
                if j2_s < j1_s + j1_l + 1: continue
                jp_gen.copy_to(st189, g); sj.refresh_base()
                for r in range(189, 264):
                    p = base_l22[r]
                    b = p.button & ~0x8000
                    if j1_s <= r < j1_s + j1_l or j2_s <= r < j2_s + j2_l:
                        b |= 0x8000
                    g.step_game(GamePad(b, p.stick_x, p.stick_y))
                dp = math.dist(sj.pos, t263_pos)
                rg = get_rng()
                if sj.action == t263_act and dp < 200:
                    if rg not in uniq or dp < uniq[rg][0]:
                        uniq[rg] = (dp, abs(sj.fvel - t263_fv), j1_s, j1_l, j2_s, j2_l)

print(f"Found {len(uniq)} unique rng@263 with same_act & dp<200u!")

# Test ALL unique rng@263 in oracle at st263!
jackpots = []
w87 = []
for rg, info in sorted(uniq.items(), key=lambda kv: kv[1][0]):
    jp_gen.copy_to(st263, g); sj.refresh_base()
    set_rng(rg)
    c495 = c642 = 0; mri2 = -1
    for r in range(264, 1360):
        g.step_game(base_l22[r])
        if r == 495: c495 = sj.coins
        elif r == 642: c642 = sj.coins
        elif r == 978: mri2 = get_obj_act(28)
    if sj.coins >= 92 and sj.level == 22 and sj.area == 2:
        jackpots.append((rg, info, c495, c642, mri2, sj.coins))
        print(f"  *** 92c JACKPOT!! rng263=0x{rg:04x} dp={info[0]:5.1f} dfv={info[1]:.2f} j=({info[2]}+{info[3]},{info[4]}+{info[5]}) -> c495={c495} c642={c642} mri2={mri2} c1359={sj.coins} ***")
    elif c642 >= 37 and mri2 == 3 and sj.coins >= 87:
        w87.append((rg, info, c495, c642, mri2, sj.coins))
        if len(w87) <= 10:
            print(f"  87c+mri2! rng263=0x{rg:04x} dp={info[0]:5.1f} dfv={info[1]:.2f} j=({info[2]}+{info[3]},{info[4]}+{info[5]}) -> c495={c495} c642={c642} mri2={mri2} c1359={sj.coins}")

print(f"TOTAL: {len(jackpots)} DIRECT 92c JACKPOTS, {len(w87)} 87c+mri2==3 candidates!")
