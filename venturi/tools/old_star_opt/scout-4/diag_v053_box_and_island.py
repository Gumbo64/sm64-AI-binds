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

# 1. Check US vs JP at r=630..640 to see EXACTLY which coin US got at r=638 that JP missed!
us_gen = SM64GameGenerator.from_file(jp_core.US_ROM)
gu = us_gen.create_game(); su = jp_core.FastState(gu, jp_core.US)
for i in range(US_L22A1 + 642):
    gu.step_game(pus[i])
    r = i - US_L22A1
    if 632 <= r <= 640:
        print(f"US r={r}: c={su.coins:2d} pos=({su.pos[0]:6.1f},{su.pos[1]:5.1f},{su.pos[2]:6.1f}) rng={ctypes.c_uint16.from_address(su.base+jp_core.US['gRandomSeed16']).value:#06x}")

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_L22A1 + 642):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
    r = i - JP_L22A1
    if 632 <= r <= 640:
        print(f"JP r={r}: c={sj.coins:2d} pos=({sj.pos[0]:6.1f},{sj.pos[1]:5.1f},{sj.pos[2]:6.1f}) rng={ctypes.c_uint16.from_address(sj.base+jp_core.JP['gRandomSeed16']).value:#06x}")

# Test: at r=625, if we vary gRandomSeed16 (or nudge r=500..625), how many coins can we get at r=640?
# Even simpler: at r=635, Mario lands on the puzzle piece (y=152) — check what happens if we stay on the ground 3..6 frames turning left/right to sweep obj[182] (-5175, 248, 939)!
jp_gen.copy_to(jp_gen.copy(g), g) # dummy
g2 = jp_gen.create_game(); sj2 = jp_core.FastState(g2, jp_core.JP)
for i in range(JP_L22A1 + 632):
    g2.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
st632 = jp_gen.copy(g2)
print("\n=== TEST SWEEPING obj[182] AT r=635..641 (EXTRA 2..5f ON PUZZLE) ===")
for ang in range(0, 360, 30):
    sx = int(round(127 * math.cos(ang * math.pi / 180)))
    sy = int(round(127 * math.sin(ang * math.pi / 180)))
    jp_gen.copy_to(st632, g2); sj2.refresh_base()
    c_max = 0
    for r in range(632, 646):
        o = base_l22[r]
        if r >= 635:
            p = GamePad(o.button & ~0x8000, sx, sy)
        else: p = o
        g2.step_game(p)
        if sj2.coins > c_max: c_max = sj2.coins
    if c_max >= 37:
        print(f"  ang={ang:3d} st=({sx:4d},{sy:4d}): c_max={c_max} @645 pos={tuple(round(v,1) for v in sj2.pos)}")

# 2. Now check Patch E: jump onto the y=307 platform cleanly at r=1135..1145 AFTER grabbing bc88 at r=1086!
# Print US r=1130..1170 so we see exact jump-up onto the y=307 platform!
print("\n=== US r=1130..1170 JUMP ONTO y=307 ISLAND ===")
for i in range(US_L22A1 + 642, US_L22A1 + 1171):
    gu.step_game(pus[i])
    r = i - US_L22A1
    if 1130 <= r <= 1170 and (r % 5 == 0 or r in (1136, 1137, 1144, 1152)):
        print(f"  US r={r}: pos=({su.pos[0]:6.1f},{su.pos[1]:5.1f},{su.pos[2]:6.1f}) act={su.action:#x} btn={pus[i].button:#x} st=({pus[i].stick_x:4d},{pus[i].stick_y:4d})")
