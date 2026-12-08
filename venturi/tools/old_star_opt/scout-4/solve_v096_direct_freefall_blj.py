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
print(f"st464: pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) yaw={sj.yaw} act={sj.action:x}")

# Wait: look at r=475..512 in v096_opt!
# At r=464, Mario is at (-972.1, 1690.0, -38.3).
# At r=477, c118 is at (-953.8, 1451.7, -160.0), moving west-up toward (-1167, 1632, -160) at r=505!
# Wait: what is the west edge of the y=1690 static floor? Let's check!
# Remember Mario was at (-1036.6, 1690.0, -215.1) at r=420! So y=1690 extends past x=-1036!
# Even simpler: start from r=420 (or r=464): walk to x=-1050, z=-250, jump west off y=1690 onto c118 at r=475..495!
# Once standing on c118 at r=490 (ALREADY riding c118!!):
# Face yaw ~ 25265 (stick (-84,-95)), do a Long Jump at r=480..485, air-brake backward to fv=-15 so Mario lands in ACT_LONG_JUMP_LAND ON c118 at r=505..507!
# THEN pump Z+A 5..8 times -> fly straight into Star (-5739.1, -885.2, 4954.3) in pure ACT_FREEFALL!!

# First check where the west edge of y=1690 is at z=-200 and test dropping onto c118 from st464!
jp_gen.copy_to(st464, gj); sj.refresh_base()
print("\n=== Test walking (-127, 0) [wait: earlier s=(+127,0) gave yaw=-4096; let's check walking onto c118 from st464!] ===")
# Remember at r=475: s=(-127,0) -> yaw=16384 (+x!), s=(+127,0) -> yaw=-4096 (-x/+z!), s=(0,-127) -> yaw=-32768 (-z!), s=(-84,-95) -> yaw=+25265 (+x/-z!)
# So to move WEST (-x) and SOUTH (-z) toward c118 (-1100, -220), hold s=(+90, -90)!
# Let's test!
for sx, sy in [(127, -127), (127, -60), (127, 0), (80, -100)]:
    jp_gen.copy_to(st464, gj); sj.refresh_base()
    for k in range(1, 25):
        gj.step_game(GamePad(0, sx, sy))
        if k in (10, 20, 24):
            mb = sj.base + jp_core.JP["gMarioStates"]
            fy = ctypes.c_float.from_address(mb + 0x70).value
            print(f"  s=({sx:4d},{sy:4d}) r={464+k}: pos=({sj.pos[0]:7.1f},{sj.pos[1]:6.1f},{sj.pos[2]:6.1f}) fy={fy:6.1f} yaw={sj.yaw:6d} act={sj.action:08x}")
