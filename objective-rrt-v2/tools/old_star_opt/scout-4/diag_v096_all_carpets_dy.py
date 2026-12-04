import sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
for i in range(143102): gj.step_game(p96_opt[i])
for r in range(1, 45): gj.step_game(p96_opt[143101 + r])

# 1) Find ALL objects near spawn (2645, -1833, 2071)
print("=== 1) Objects near spawn (x=1500..3500, y=-2200..-1400, z=1000..3000) ===")
op = sj.base + jp_core.JP["gObjectPool"]
for idx in range(240):
    a = op + idx * 0x260
    af = ctypes.c_int16.from_address(a + 0x74).value
    if af == 0: continue
    ox = ctypes.c_float.from_address(a + 0xa0).value
    oy = ctypes.c_float.from_address(a + 0xa4).value
    oz = ctypes.c_float.from_address(a + 0xa8).value
    beh = ctypes.c_uint32.from_address(a + 0x20c).value
    if 1500 <= ox <= 3500 and -2200 <= oy <= -1400 and 1000 <= oz <= 3000:
        print(f"  obj[{idx:3d}] beh={beh:08x} pos=({ox:7.1f},{oy:7.1f},{oz:6.1f})")

# 2) Measure exact dy/f of obj[118] and obj[119] for 260f after stepping on them!
for r in range(45, 275): gj.step_game(p96_opt[143101 + r])
st274 = jp_gen.copy(gj)

for oidx in (118, 119):
    jp_gen.copy_to(st274, gj); sj.refresh_base()
    op = sj.base + jp_core.JP["gObjectPool"]
    a = op + oidx * 0x260
    ox = ctypes.c_float.from_address(a + 0xa0).value
    oy = ctypes.c_float.from_address(a + 0xa4).value
    oz = ctypes.c_float.from_address(a + 0xa8).value
    mb = sj.base + jp_core.JP["gMarioStates"]
    ctypes.c_float.from_address(mb + 0x3c).value = ox
    ctypes.c_float.from_address(mb + 0x40).value = oy + 40.0
    ctypes.c_float.from_address(mb + 0x44).value = oz
    ctypes.c_float.from_address(mb + 0x54).value = 0.0
    print(f"\n=== 2) obj[{oidx}] dy/f profile (triggered at t=0, pos=({ox:.0f},{oy:.0f},{oz:.0f})) ===")
    prev_y = oy
    first_75 = None
    for k in range(1, 280):
        # keep Mario standing on it so it doesn't despawn/stop
        gj.step_game(GamePad(0, 0, 0))
        nx = ctypes.c_float.from_address(a + 0xa0).value
        ny = ctypes.c_float.from_address(a + 0xa4).value
        nz = ctypes.c_float.from_address(a + 0xa8).value
        dy = ny - prev_y
        if dy >= 7.5 and first_75 is None:
            first_75 = (k, nx, ny, nz, dy)
            print(f"  *** FIRST dy>=7.5 at +{k:3d}f!! pos=({nx:.1f},{ny:.1f},{nz:.1f}) dy={dy:+.2f} ***")
        if k % 25 == 0:
            print(f"  +{k:3d}f: pos=({nx:7.1f},{ny:6.1f},{nz:6.1f}) dy={dy:+.2f}")
        prev_y = ny
