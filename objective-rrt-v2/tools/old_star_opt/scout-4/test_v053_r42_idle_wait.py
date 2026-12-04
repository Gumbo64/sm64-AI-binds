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
for i in range(JP_L22A1): g.step_game(p53[i])

# Find exact first ACT_IDLE / controllable frame in L22A1!
for r in range(60):
    g.step_game(base_l22[r])
    if r <= 50 and (r % 5 == 0 or sj.action != 0x1924):
        print(f"  r={r:2d}: act={sj.action:#10x} pos=({sj.pos[0]:6.1f},{sj.pos[1]:5.1f},{sj.pos[2]:6.1f}) btn={base_l22[r].button:#x} st=({base_l22[r].stick_x:4d},{base_l22[r].stick_y:4d})")

# Also check if waiting k=1..16 frames on the L22A2 STAR SELECT SCREEN (f=94615..94658) OR in L22A1 at r=first_idle enters L22A2 Volcano cleanly!
g2 = jp_gen.create_game(); sj2 = jp_core.FastState(g2, jp_core.JP)
for i in range(JP_L22A1): g2.step_game(p53[i])
# Find first frame where base_l22 has non-zero input or Mario lands (around r=35..45)
st_entry = jp_gen.copy(g2)
# Find exact landing frame r_land
r_land = None
for r in range(60):
    g2.step_game(base_l22[r])
    if r_land is None and sj2.action == 0x0c400201:
        r_land = r + 1
print(f"\nFirst ACT_IDLE frame: r_land={r_land}")

if r_land:
    jp_gen.copy_to(st_entry, g2); sj2.refresh_base()
    for r in range(r_land): g2.step_game(base_l22[r])
    st_idle = jp_gen.copy(g2)
    print(f"=== TEST WAITING k=0..17 IDLE FRAMES AT r={r_land} (0.000u EXACT!) ===")
    for k in range(18):
        jp_gen.copy_to(st_idle, g2); sj2.refresh_base()
        for _ in range(k): g2.step_game(GamePad(0, 0, 0))
        rng_k = ctypes.c_uint16.from_address(sj2.base + jp_core.JP["gRandomSeed16"]).value
        c495 = 0; c642 = 0
        for r in range(r_land, 1360):
            g2.step_game(base_l22[r])
            if r == 495: c495 = sj2.coins
            if r == 642: c642 = sj2.coins
        print(f"  wait k={k:2d}f (rng={rng_k:#06x}): L{sj2.level}A{sj2.area} coins={sj2.coins:2d} (c495={c495:2d}, c642={c642:2d}) pos={tuple(round(v,1) for v in sj2.pos)}")
