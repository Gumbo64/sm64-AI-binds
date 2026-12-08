import sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
for i in range(143102): gj.step_game(p96_opt[i])

# 1) Inspect r=460..515 of v096_opt to see where Mario is relative to obj[118] at r=490..512!
print("=== 1) v096_opt r=475..515 vs obj[118] ===")
for r in range(1, 516):
    pad = p96_opt[143101 + r]
    gj.step_game(pad)
    if r == 475: st475 = jp_gen.copy(gj)
    if r == 495: st495 = jp_gen.copy(gj)
    if 475 <= r <= 515 and (r % 3 == 0 or r >= 503):
        op = sj.base + jp_core.JP["gObjectPool"]
        a118 = op + 118 * 0x260
        ox = ctypes.c_float.from_address(a118 + 0xa0).value
        oy = ctypes.c_float.from_address(a118 + 0xa4).value
        oz = ctypes.c_float.from_address(a118 + 0xa8).value
        mb = sj.base + jp_core.JP["gMarioStates"]
        fy = ctypes.c_float.from_address(mb + 0x70).value
        print(f"  r={r:3d} M=({sj.pos[0]:7.1f},{sj.pos[1]:6.1f},{sj.pos[2]:5.1f}) fy={fy:6.1f} fv={sj.fvel:6.2f} yaw={sj.yaw:6d} act={sj.action:08x} | c118=({ox:7.1f},{oy:6.1f},{oz:5.1f})")

# 2) Test ZERO-RAM-EDIT drop onto obj[118] at r=505 from st475 (walking west onto obj[118] at r=480..504, facing yaw ~ 25265 or 16384)!
# Wait: at r=475, Mario is at (-963.2, 1690.0, -38.3) and obj[118] is at (-936, 1445, -160) rising!
# At r=505, obj[118] is at (-1167, 1631.9, -160) -> top floor fy = 1651!
# So Mario can simply walk/drop off y=1690 at r=498 directly onto obj[118] at r=505 facing yaw=16384 or yaw=25265, and IMMEDIATELY BLJ at r=505!!
print("\n=== 2) Test ZERO-RAM-EDIT BLJ starting at r=505 (from st475)! ===")
# First check what camera stick at r=475 gives yaw=16384 vs yaw=25265!
for sx, sy in [(127, 0), (-127, 0), (0, 127), (0, -127), (-84, -95), (84, 95)]:
    jp_gen.copy_to(st475, gj); sj.refresh_base()
    for _ in range(10): gj.step_game(GamePad(0, sx, sy))
    print(f"  r=475 s=({sx:4d},{sy:4d}) -> yaw={sj.yaw:6d} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})")
