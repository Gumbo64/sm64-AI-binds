import sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
for i in range(143102): gj.step_game(p96_opt[i])
for r in range(1, 175): gj.step_game(p96_opt[143101 + r])
st174 = jp_gen.copy(gj)
print(f"st174: pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.2f} yaw={sj.yaw} act={sj.action:x}")

# 1) Dump ALL surfaces (floors, walls, ceilings!) near x in [2400..3100], y in [-400..+300], z in [-50..450]!
base_ptr = 0x00ca54d0
n_found = 1019
print("\n=== All surfaces near the r=175 slope (x=2400..3100, y=-400..300, z=-50..450) ===")
for i in range(n_found):
    a = sj.base + base_ptr + i * 0x30
    nx = ctypes.c_float.from_address(a + 0x1c).value
    ny = ctypes.c_float.from_address(a + 0x20).value
    nz = ctypes.c_float.from_address(a + 0x24).value
    v1x = ctypes.c_int16.from_address(a + 0x0a).value
    v1y = ctypes.c_int16.from_address(a + 0x0c).value
    v1z = ctypes.c_int16.from_address(a + 0x0e).value
    v2x = ctypes.c_int16.from_address(a + 0x10).value
    v2y = ctypes.c_int16.from_address(a + 0x12).value
    v2z = ctypes.c_int16.from_address(a + 0x14).value
    v3x = ctypes.c_int16.from_address(a + 0x16).value
    v3y = ctypes.c_int16.from_address(a + 0x18).value
    v3z = ctypes.c_int16.from_address(a + 0x1a).value
    cx = (v1x + v2x + v3x) / 3.0
    cy = (v1y + v2y + v3y) / 3.0
    cz = (v1z + v2z + v3z) / 3.0
    if 2400 <= cx <= 3100 and -400 <= cy <= 300 and -50 <= cz <= 450:
        kind = "FLOOR" if ny > 0.01 else ("CEIL " if ny < -0.01 else "WALL ")
        print(f"  [{i:4d}] {kind} n=({nx:+.2f},{ny:+.2f},{nz:+.2f}) c=({cx:6.1f},{cy:6.1f},{cz:5.1f}) v=({v1x},{v1y},{v1z})-({v2x},{v2y},{v2z})-({v3x},{v3y},{v3z})")

# 2) Also test a quick BLJ starting at r=174..176 on the slope!
# Face -x (yaw=-16384), jump backwards (+x up the slope!)
# First check what camera stick maps to yaw=-16384 vs +16384 at r=174!
print("\n=== Camera stick -> yaw check at r=174 ===")
for sx, sy in [(127, 0), (-127, 0), (0, 127), (0, -127)]:
    jp_gen.copy_to(st174, gj); sj.refresh_base()
    for _ in range(8): gj.step_game(GamePad(0, sx, sy))
    print(f"  s=({sx:4d},{sy:4d}) -> yaw={sj.yaw:6d} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})")
