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

# 1. Check US Mr.I #2 death & Blue Coin trajectory at r=970..1095!
us_gen = SM64GameGenerator.from_file(jp_core.US_ROM)
gu = us_gen.create_game(); su = jp_core.FastState(gu, jp_core.US)
for i in range(US_L22A1): gu.step_game(pus[i])
print("=== US MR.I #2 DEATH & BLUE COIN ===")
for r in range(1096):
    gu.step_game(pus[US_L22A1 + r])
    if r in (970, 972, 973, 974, 975):
        o28 = su.base + jp_core.US["gObjectPool"] + 28 * 0x260
        print(f"  US r={r}: mri2 act={ctypes.c_int32.from_address(o28+0x14c).value} f108={ctypes.c_int32.from_address(o28+0x108).value}")
    if r in (1080, 1084, 1088, 1090, 1091, 1092):
        pool = su.base + jp_core.US["gObjectPool"]
        bcs = []
        for i in range(240):
            bo = pool + i * 0x260
            if not ctypes.c_uint16.from_address(bo + 0x74).value: continue
            if not (ctypes.c_uint32.from_address(bo + 0x130).value & 0x10): continue
            ox = ctypes.c_float.from_address(bo + 0xa0).value
            oy = ctypes.c_float.from_address(bo + 0xa4).value
            oz = ctypes.c_float.from_address(bo + 0xa8).value
            if abs(ox - 6673) < 600 and abs(oz + 3060) < 600:
                bcs.append((i, round(ox,1), round(oy,1), round(oz,1)))
        print(f"  US r={r}: c={su.coins} Mario={tuple(round(v,1) for v in su.pos)} bc={bcs}")

# 2. Also check what happens on JP if we shift r=1170..1359 by extra = +4, +6, +8, +10, +12 frames (does ANY moving platform break?)!
jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
base_l22 = []
for r in range(1360):
    if 264 <= r <= 382: base_l22.append(GamePad(*lk["pads"][r - 264]))
    elif 685 <= r <= 708: base_l22.append(GamePad(*pab["pads_b"][r - 685]))
    else: base_l22.append(pus[US_L22A1 + r])
for i in range(JP_L22A1 + 1170):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
st1170 = jp_gen.copy(g)
print("\n=== TEST IF EXTRA FRAMES (+2..+12f) AT r=1170 STILL ENTER L22A2 VOLCANO CLEANLY ===")
for extra in [0, 2, 4, 6, 8, 10, 12, 16]:
    jp_gen.copy_to(st1170, g); sj.refresh_base()
    # Check gAreaUpdateCounter / gGlobalTimer shift by advancing gGlobalTimer or checking moving platforms
    # Just step `extra` idle frames? No, wait: let's advance ONLY gAreaUpdateCounter by extra to test platform phase!
    # Actually let's check moving platforms in 1170..1359 by printing Mario's y/pos at 1170..1359!
    if extra == 0:
        for r in range(1170, 1360):
            g.step_game(base_l22[r])
            if r % 20 == 0 or r in (1240, 1260, 1280, 1300, 1320, 1340, 1358):
                print(f"  r={r:4d}: L{sj.level}A{sj.area} c={sj.coins:2d} pos=({sj.pos[0]:6.0f},{sj.pos[1]:4.0f},{sj.pos[2]:6.0f}) act={sj.action:#x}")
