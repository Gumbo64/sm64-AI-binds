import sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
for i in range(143102): gj.step_game(p96_opt[i])
for r in range(1, 465): gj.step_game(p96_opt[143101 + r])
st464 = jp_gen.copy(gj)

# Step 1: Drop onto obj[118] by r=484 using (80,-100) for 10f then (0,0) to land cleanly on SE side of carpet!
jp_gen.copy_to(st464, gj); sj.refresh_base()
pads_drop = []
for k in range(1, 22):
    p = GamePad(0, 80, -100) if k <= 8 else GamePad(0, 0, 0)
    gj.step_game(p)
    pads_drop.append(p)
op = sj.base + jp_core.JP["gObjectPool"]
a118 = op + 118 * 0x260
ox = ctypes.c_float.from_address(a118 + 0xa0).value
oy = ctypes.c_float.from_address(a118 + 0xa4).value
oz = ctypes.c_float.from_address(a118 + 0xa8).value
print(f"After drop (r={464+len(pads_drop)}): M=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) yaw={sj.yaw} act={sj.action:x} | c118=({ox:.1f},{oy:.1f},{oz:.1f})")
st485 = jp_gen.copy(gj)

# Step 2: Walk to SE corner of c118 facing yaw ~ 24800..26000 (stick around (-84,-95)), then Long Jump at r_lj in [488..495],
# air-brake backward so Mario lands on c118 at r=505..510 with fv < -10 in ACT_LONG_JUMP_LAND, then pump Z+A n_pumps times -> fly into Star!!
SX, SY, SZ = -5739.1, -885.2, 4954.3

# First test walking (-84,-95) from st485 -> Z -> Z+A -> air-brake (+84,+95) and print landing frame on c118!
jp_gen.copy_to(st485, gj); sj.refresh_base()
print("\n=== Trace LJ on c118 starting at r=486 with turn stick (-84,-95) ===")
for k in range(1, 35):
    r = 485 + k
    if k <= 7:
        p = GamePad(0, -84, -95)
    elif k == 8:
        p = GamePad(0x2000, -84, -95) # Z crouch-slide
    elif k == 9:
        p = GamePad(0xa000, -84, -95) # Z+A Long Jump!
    elif sj.action == 0x03000888:
        p = GamePad(0x2000, 84, 95)   # Air-brake backward!
    else:
        btn = 0xa000 if (k % 2 == 1) else 0x2000
        p = GamePad(btn, 84, 95)
    gj.step_game(p)
    ox = ctypes.c_float.from_address(a118 + 0xa0).value
    oy = ctypes.c_float.from_address(a118 + 0xa4).value
    oz = ctypes.c_float.from_address(a118 + 0xa8).value
    if k in (7, 8, 9, 15, 20, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32, 33, 34):
        print(f"  r={r:3d} M=({sj.pos[0]:7.1f},{sj.pos[1]:6.1f},{sj.pos[2]:6.1f}) fv={sj.fvel:7.2f} yaw={sj.yaw:6d} act={sj.action:08x} | c118=({ox:7.1f},{oy:6.1f},{oz:5.1f})")
