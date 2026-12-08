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

# Base 86-coin +0f L22A1 sequence (lk[264..382] + pab.pads_b[685..708] + US elsewhere!)
base_l22 = []
for r in range(1360):
    if 264 <= r <= 382: base_l22.append(GamePad(*lk["pads"][r - 264]))
    elif 685 <= r <= 708: base_l22.append(GamePad(*pab["pads_b"][r - 685]))
    else: base_l22.append(pus[US_L22A1 + r])

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_L22A1): g.step_game(p53[i])
for r in range(540): g.step_game(base_l22[r])
st540 = jp_gen.copy(g)
for r in range(540, 976): g.step_game(base_l22[r])
st976 = jp_gen.copy(g)
for r in range(976, 1360): g.step_game(base_l22[r])
print(f"Base verify: L{sj.level}A{sj.area} coins={sj.coins} pos={tuple(round(v,1) for v in sj.pos)}")

# 1. Scan r=976..1088 nudges (after Mr.I #2 is dead at r=975!) — check if ANY 1-2 unit nudge or B/Z/C tap hits 91 coins!
print("\n=== SCAN r=976..1088 FOR MR.I #2 BLUE COIN GRAB (+5 -> 91c) ===")
hits_late = []
for rn in range(976, 1089):
    o = base_l22[rn]
    for dsx, dsy in [(1,0),(-1,0),(0,1),(0,-1),(2,0),(-2,0),(0,2),(0,-2)]:
        nx = max(-128, min(127, o.stick_x + dsx)); ny = max(-128, min(127, o.stick_y + dsy))
        if nx == o.stick_x and ny == o.stick_y: continue
        jp_gen.copy_to(st976, g); sj.refresh_base()
        for r in range(976, 1360):
            p = GamePad(o.button, nx, ny) if r == rn else base_l22[r]
            g.step_game(p)
            if r == 1120 and sj.level != 22: break
        if sj.level == 22 and sj.area == 2 and sj.coins > 86:
            hits_late.append((sj.coins, rn, dsx, dsy))
hits_late.sort(reverse=True)
print(f"Late hits (>86c): {len(hits_late)}  top10={hits_late[:10]}")

# 2. Scan r=540..638 nudges — check if ANY 1-2 unit nudge grabs +1/+2 at r=553 or r=638 AND keeps clean L22A2 entry (maybe even >= 92!!)!
print("\n=== SCAN r=540..638 FOR +1..+7 COINS (obj[42] / 5-coin box / Mr.I #2 RNG!) ===")
hits_mid = []
for rn in range(540, 639):
    o = base_l22[rn]
    for dsx, dsy in [(1,0),(-1,0),(0,1),(0,-1),(2,0),(-2,0),(0,2),(0,-2)]:
        nx = max(-128, min(127, o.stick_x + dsx)); ny = max(-128, min(127, o.stick_y + dsy))
        if nx == o.stick_x and ny == o.stick_y: continue
        jp_gen.copy_to(st540, g); sj.refresh_base()
        for r in range(540, 1360):
            p = GamePad(o.button, nx, ny) if r == rn else base_l22[r]
            g.step_game(p)
            if r == 785 and sj.level != 22: break
            if r == 1120 and sj.level != 22: break
        if sj.level == 22 and sj.area == 2 and sj.coins > 86:
            hits_mid.append((sj.coins, rn, dsx, dsy))
hits_mid.sort(reverse=True)
print(f"Mid hits (>86c): {len(hits_mid)}  top15={hits_mid[:15]}")
