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

# Checkpoints along base_l22
for i in range(JP_L22A1 + 1086):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
    r = i - JP_L22A1
    if r == 495: st496 = jp_gen.copy(g)
    elif r == 578: st578 = jp_gen.copy(g); t578_pos = sj.pos; t578_act = sj.action; t578_c = sj.coins
    elif r == 974: st975 = jp_gen.copy(g)
    elif r == 1042: st1042 = jp_gen.copy(g); t1042_pos = sj.pos; t1042_act = sj.action; t1042_c = sj.coins
    elif r == 1085: st1085 = jp_gen.copy(g); t1085_pos = sj.pos; t1085_act = sj.action; t1085_c = sj.coins

# === TEST A: Mini-hops on r=1015..1040 (flat lava U-turn) -> check unique rng@1075 & auto-grab Mr.I #2 (+5)! ===
print("=== TEST A: Mini-hops on r=1015..1040 (checking rng@1085 & dp@1042, dp@1085) ===")
uniq_a = {}
# 1-hop and 2-hop combos in 1015..1040, plus shifting j2(1000) in 998..1002
for j2 in (999, 1000, 1001):
    for h_start in range(1014, 1036):
        for h_len in (1, 2, 3, 4, 5):
            jp_gen.copy_to(st975, g); sj.refresh_base()
            for r in range(975, 1086):
                p = base_l22[r]
                b = p.button
                if r in (999, 1000, 1001): b &= ~0x8000
                if r == j2: b |= 0x8000
                if h_start <= r < h_start + h_len: b |= 0x8000
                g.step_game(GamePad(b, p.stick_x, p.stick_y))
                if r == 1042: dp42 = math.dist(sj.pos, t1042_pos); c42 = sj.coins
                if r == 1075: rng75 = get_rng()
            dp85 = math.dist(sj.pos, t1085_pos)
            if sj.coins >= t1085_c and dp85 < 250:
                if rng75 not in uniq_a or dp85 < uniq_a[rng75][0]:
                    # Check oracle at st1075 AND actual continuation!
                    for r in range(1086, 1098): g.step_game(base_l22[r])
                    uniq_a[rng75] = (dp85, dp42, c42, sj.coins, j2, h_start, h_len)

print(f"TEST A: Found {len(uniq_a)} unique rng@1075 with c>=70 & dp85<250!")
# Test oracle on ALL unique rng75!
st1075 = None
jp_gen.copy_to(st975, g); sj.refresh_base()
for r in range(975, 1076): g.step_game(base_l22[r])
st1075 = jp_gen.copy(g)

ora_hits = []
for rg, info in sorted(uniq_a.items(), key=lambda kv: kv[1][0]):
    jp_gen.copy_to(st1075, g); sj.refresh_base()
    set_rng(rg)
    for r in range(1076, 1098): g.step_game(base_l22[r])
    if sj.coins >= 75 or info[3] >= 75:
        ora_hits.append((rg, sj.coins, info))
        print(f"  STAGE2 HIT! rng75=0x{rg:04x} ora_c={sj.coins} act_c={info[3]} dp85={info[0]:.1f} dp42={info[1]:.1f} j2={info[4]} hop=({info[5]},len={info[6]})")
print(f"Total TEST A hits: {len(ora_hits)}")

# === TEST B: Mini-hops on r=496..514 (flat ground!) + j1 in 514..517 + j2 in 535..538 -> check unique rng@578! ===
print("\n=== TEST B: Mini-hops on r=496..514 -> check unique rng@578 & c642>=37 + mri2==3 ===")
uniq_b = {}
for h_start in range(496, 512):
    for h_len in (1, 2, 3, 4, 5):
        for j1 in (514, 515, 516):
            jp_gen.copy_to(st496, g); sj.refresh_base()
            for r in range(496, 579):
                p = base_l22[r]
                b = p.button
                if r in (514, 515, 516): b &= ~0x8000
                if r == j1: b |= 0x8000
                if h_start <= r < h_start + h_len: b |= 0x8000
                g.step_game(GamePad(b, p.stick_x, p.stick_y))
            dp = math.dist(sj.pos, t578_pos)
            rg = get_rng()
            if sj.coins >= t578_c and sj.action == t578_act and dp < 200:
                if rg not in uniq_b or dp < uniq_b[rg][0]:
                    uniq_b[rg] = (dp, h_start, h_len, j1)
print(f"TEST B: Found {len(uniq_b)} unique rng@578 with c>=31, same_act, dp<200!")
for rg, (dp, hs, hl, j1) in sorted(uniq_b.items(), key=lambda kv: kv[1][0]):
    jp_gen.copy_to(st578, g); sj.refresh_base()
    set_rng(rg)
    c642 = 0; mri2 = -1
    for r in range(579, 1360):
        g.step_game(base_l22[r])
        if r == 642: c642 = sj.coins
        elif r == 978: mri2 = get_obj_act(28)
    if (c642 >= 37 and mri2 == 3) or sj.coins >= 91:
        print(f"  STAGE1 HIT! rng578=0x{rg:04x} dp578={dp:5.1f} hop=({hs},len={hl}) j1={j1} -> c642={c642} mri2={mri2} c1359={sj.coins} L{sj.level}A{sj.area}")
