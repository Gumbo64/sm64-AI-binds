import sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
for i in range(143102): gj.step_game(p96_opt[i])
for r in range(1, 185): gj.step_game(p96_opt[143101 + r])
st184 = jp_gen.copy(gj)

base_ptr = 0x00ca54d0
n_found = 1019
print("=== Surfaces around (3000..4600, 0..600, 200..1500) ===")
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
    if 3000 <= cx <= 4600 and 0 <= cy <= 600 and 200 <= cz <= 1500:
        kind = "FLOOR" if ny > 0.01 else ("CEIL " if ny < -0.01 else "WALL ")
        print(f"  [{i:4d}] {kind} n=({nx:+.2f},{ny:+.2f},{nz:+.2f}) c=({cx:6.1f},{cy:5.1f},{cz:5.1f}) v=({v1x},{v1y},{v1z})-({v2x},{v2y},{v2z})-({v3x},{v3y},{v3z})")

# Also check ALL objects near (3000..4600, 0..600, 200..1500)
print("\n=== Objects near (3000..4600, 0..600, 200..1500) ===")
op = sj.base + jp_core.JP["gObjectPool"]
for idx in range(240):
    a = op + idx * 0x260
    af = ctypes.c_int16.from_address(a + 0x74).value
    if af == 0: continue
    ox = ctypes.c_float.from_address(a + 0xa0).value
    oy = ctypes.c_float.from_address(a + 0xa4).value
    oz = ctypes.c_float.from_address(a + 0xa8).value
    beh = ctypes.c_uint32.from_address(a + 0x20c).value
    if 2800 <= ox <= 5000 and -200 <= oy <= 700 and 0 <= oz <= 1800:
        print(f"  obj[{idx:3d}] beh={beh:08x} pos=({ox:7.1f},{oy:6.1f},{oz:6.1f})")

# Test ceiling BLJ right at (3791.3, 205.0, 887.3)!
print("\n=== Test ceiling BLJ at (3791.3, 205.0, 887.3) ===")
jp_gen.copy_to(st184, gj); sj.refresh_base()
mb = sj.base + jp_core.JP["gMarioStates"]
ctypes.c_float.from_address(mb + 0x3c).value = 3791.0
ctypes.c_float.from_address(mb + 0x40).value = 205.0
ctypes.c_float.from_address(mb + 0x44).value = 887.0
ctypes.c_float.from_address(mb + 0x54).value = -20.0
ctypes.c_int16.from_address(mb + 0x2e).value = 21691 # backwards -> straight to Star (-5739,-885,4954)!
ctypes.c_uint32.from_address(mb + 0x0c).value = 0x00000479
for k in range(1, 25):
    btn = 0xa000 if (sj.action == 0x00000479) else 0x2000
    gj.step_game(GamePad(btn, 0, 0))
    fy = ctypes.c_float.from_address(mb + 0x70).value
    print(f"  +{k:2d}f btn={btn:04x} pos=({sj.pos[0]:7.1f},{sj.pos[1]:6.1f},{sj.pos[2]:6.1f}) fy={fy:6.1f} vy={sj.vel[1]:5.1f} fv={sj.fvel:7.2f} act={sj.action:08x}")
    if sj.pos[1] < 0: break
