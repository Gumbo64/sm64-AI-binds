import sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
for i in range(143102): gj.step_game(p96_opt[i])

# 1) Inspect r=510..526 of v096_opt with ceil_y, floor_y, vel[1], btn, action!
print("=== 1) Why did r=512..525 BLJ in 2 frames on obj[118]? ===")
for r in range(1, 526):
    pad = p96_opt[143101 + r]
    gj.step_game(pad)
    if 510 <= r <= 525:
        mb = sj.base + jp_core.JP["gMarioStates"]
        fy = ctypes.c_float.from_address(mb + 0x70).value
        cy = ctypes.c_float.from_address(mb + 0x74).value
        print(f"  r={r:3d} btn={pad.button:04x} pos=({sj.pos[0]:7.1f},{sj.pos[1]:6.1f},{sj.pos[2]:5.1f}) fy={fy:6.1f} cy={cy:7.1f} vy={sj.vel[1]:5.1f} fv={sj.fvel:7.2f} act={sj.action:08x}")

# 2) Check ALL ceilings in L15A1! (ny < -0.5)
print("\n=== 2) Check ceilings near obj[118] & obj[119] (z in [-500..200], x in [-2000..2500]) ===")
base_ptr = 0x00ca54d0
n_found = 1019
for i in range(n_found):
    a = sj.base + base_ptr + i * 0x30
    ny = ctypes.c_float.from_address(a + 0x20).value
    if ny < -0.5:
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
        if -2000 <= cx <= 2500 and -500 <= cz <= 200 and 700 <= cy <= 2500:
            print(f"  [{i:4d}] CEIL c=({cx:7.1f},{cy:6.1f},{cz:5.1f}) ny={ny:.2f}")

# 3) Test BLJ directly on obj[118] at r=325 (rising +1.6u/f, NO ceiling!) vs r=410 (+5.5u/f, NO ceiling!)!
# Wait: on a rising carpet WITHOUT a ceiling, if you press Z+A (ACT_LONG_JUMP), does Mario's y rise +30u or stay on carpet?!
print("\n=== 3) Test Z+A BLJ on obj[118] at r=325 (just after obj[118] starts moving!) ===")
gj2 = jp_gen.create_game(); sj2 = jp_core.FastState(gj2, jp_core.JP)
for i in range(143102): gj2.step_game(p96_opt[i])
for r in range(1, 330): gj2.step_game(p96_opt[143101 + r])
op = sj2.base + jp_core.JP["gObjectPool"]
a118 = op + 118 * 0x260
ox = ctypes.c_float.from_address(a118 + 0xa0).value
oy = ctypes.c_float.from_address(a118 + 0xa4).value
oz = ctypes.c_float.from_address(a118 + 0xa8).value
mb = sj2.base + jp_core.JP["gMarioStates"]
ctypes.c_float.from_address(mb + 0x3c).value = ox
ctypes.c_float.from_address(mb + 0x40).value = oy + 20.0
ctypes.c_float.from_address(mb + 0x44).value = oz
ctypes.c_float.from_address(mb + 0x54).value = -20.0
ctypes.c_int16.from_address(mb + 0x2e).value = 16384
ctypes.c_uint32.from_address(mb + 0x0c).value = 0x00000479 # ACT_LONG_JUMP_LAND
for k in range(1, 15):
    btn = 0xa000 if k % 2 == 1 else 0x2000
    gj2.step_game(GamePad(btn, 127, 0))
    fy = ctypes.c_float.from_address(mb + 0x70).value
    print(f"  +{k:2d}f btn={btn:04x} pos=({sj2.pos[0]:6.1f},{sj2.pos[1]:6.1f},{sj2.pos[2]:5.1f}) fy={fy:6.1f} vy={sj2.vel[1]:5.1f} fv={sj2.fvel:7.2f} act={sj2.action:08x}")
