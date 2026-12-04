import sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
for i in range(143102): gj.step_game(p96_opt[i])

# Track obj[118], obj[119], and ALL other beh=007f9810 objects over r=250..310, AND inspect surfaces near (1580, 920, -180)!
for r in range(1, 275): gj.step_game(p96_opt[143101 + r])
obj_pool = sj.base + jp_core.JP["gObjectPool"]
print("=== All objects with beh=007f9810 in L15A1 ===")
b9810 = []
for idx in range(240):
    addr = obj_pool + idx * 0x260
    af = ctypes.c_int16.from_address(addr + 0x74).value
    if af == 0: continue
    beh = ctypes.c_uint32.from_address(addr + 0x20c).value
    if beh == 0x007f9810:
        ox = ctypes.c_float.from_address(addr + 0xa0).value
        oy = ctypes.c_float.from_address(addr + 0xa4).value
        oz = ctypes.c_float.from_address(addr + 0xa8).value
        b9810.append(idx)
        print(f"  obj[{idx:3d}] pos=({ox:7.1f},{oy:7.1f},{oz:6.1f})")

# Check ALL static surfaces near obj[119] (x in [1000..2200], y in [500..1500], z in [-600..300])
base_ptr = 0x00ca54d0
n_found = 1019
print("\n=== Static surfaces near obj[119] (1580, 920, -180) ===")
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
    if 1000 <= cx <= 2200 and 500 <= cy <= 1500 and -600 <= cz <= 300:
        kind = "FLOOR" if ny > 0.01 else ("CEIL " if ny < -0.01 else "WALL ")
        print(f"  [{i:4d}] {kind} n=({nx:+.2f},{ny:+.2f},{nz:+.2f}) c=({cx:6.1f},{cy:6.1f},{cz:5.1f}) v=({v1x},{v1y},{v1z})-({v2x},{v2y},{v2z})-({v3x},{v3y},{v3z})")

# Also probe floor_y around (1580, 920, -180) at r=274 and r=284 and r=294 (to see obj[119]'s dynamic collision!)
print("\n=== Dynamic floor_y around obj[119] (x=1300..1850, z=-350..0) at r=274..304 ===")
st274 = jp_gen.copy(gj)
for dr in (0, 10, 20, 30):
    jp_gen.copy_to(st274, gj); sj.refresh_base()
    for _ in range(dr): gj.step_game(GamePad(0, 0, 0))
    addr119 = sj.base + jp_core.JP["gObjectPool"] + 119 * 0x260
    ox = ctypes.c_float.from_address(addr119 + 0xa0).value
    oy = ctypes.c_float.from_address(addr119 + 0xa4).value
    oz = ctypes.c_float.from_address(addr119 + 0xa8).value
    print(f"  r={274+dr}: obj[119]=({ox:.1f},{oy:.1f},{oz:.1f})")
    # Check floor_y at (1580, 1300, -180) and nearby
    for px in (1400, 1500, 1580, 1660, 1740):
        jp_gen.copy_to(st274, gj); sj.refresh_base()
        for _ in range(dr): gj.step_game(GamePad(0, 0, 0))
        mb = sj.base + jp_core.JP["gMarioStates"]
        ctypes.c_float.from_address(mb + 0x3c).value = float(px)
        ctypes.c_float.from_address(mb + 0x40).value = 1300.0
        ctypes.c_float.from_address(mb + 0x44).value = -180.0
        gj.step_game(GamePad(0, 0, 0))
        fy = ctypes.c_float.from_address(mb + 0x70).value
        print(f"    x={px}: fy={fy:.1f}", end="")
    print()

# Also check what object Mario BLJ'd on at r=512..535 in v096_opt!
print("\n=== Check what object Mario BLJ'd on at r=512..535 in v096_opt! ===")
jp_gen.copy_to(st274, gj); sj.refresh_base()
for r in range(275, 535):
    gj.step_game(p96_opt[143101 + r])
    if r in (512, 520, 528, 532):
        mb = sj.base + jp_core.JP["gMarioStates"]
        fl_ptr = ctypes.c_uint32.from_address(mb + 0x68).value
        fl_obj = ctypes.c_uint32.from_address(sj.base + fl_ptr + 0x2c).value if fl_ptr else 0
        # Find object index if fl_obj != 0
        oidx = (fl_obj - jp_core.JP["gObjectPool"]) // 0x260 if fl_obj >= jp_core.JP["gObjectPool"] else -1
        beh = ctypes.c_uint32.from_address(sj.base + fl_obj + 0x20c).value if oidx >= 0 else 0
        print(f"  r={r}: pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fl_ptr={fl_ptr:08x} fl_obj={fl_obj:08x} obj_idx={oidx} beh={beh:08x}")
