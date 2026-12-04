import sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
for i in range(143102): gj.step_game(p96_opt[i])
for r in range(1, 165): gj.step_game(pus[116446 + r])

# Dump active objects in gObjectPool with pos in x=[-2000..1500], z=[2800..5200]
# SM64 Object struct size = 0x260, activeFlags at +0x74 (i16), posX/Y/Z at +0xa0, +0xa4, +0xa8 (f32), behavior at +0x20c (u32)
obj_pool = sj.base + jp_core.JP["gObjectPool"]
print("=== Active objects near V096 gap (x in [-2500..1500], z in [2800..5500]) at r=164 ===")
for idx in range(240):
    addr = obj_pool + idx * 0x260
    af = ctypes.c_int16.from_address(addr + 0x74).value
    if af == 0:
        continue
    ox = ctypes.c_float.from_address(addr + 0xa0).value
    oy = ctypes.c_float.from_address(addr + 0xa4).value
    oz = ctypes.c_float.from_address(addr + 0xa8).value
    beh = ctypes.c_uint32.from_address(addr + 0x20c).value
    if -2500 <= ox <= 1500 and 2800 <= oz <= 5500:
        print(f"  obj[{idx:3d}] af={af:04x} beh={beh:08x} pos=({ox:7.1f},{oy:7.1f},{oz:6.1f})")

# Also check if ANY object moves across x=[-1200..400], z=[3800..4700] between r=120 and r=260!
print("\n=== Track swinging/moving objects between x=-1400..600, z=3600..4800 over r=140..240 ===")
gj2 = jp_gen.create_game(); sj2 = jp_core.FastState(gj2, jp_core.JP)
for i in range(143102): gj2.step_game(p96_opt[i])
for r in range(1, 140): gj2.step_game(pus[116446 + r])
obj_pool2 = sj2.base + jp_core.JP["gObjectPool"]
# Find indices in gap region
gap_objs = []
for idx in range(240):
    addr = obj_pool2 + idx * 0x260
    af = ctypes.c_int16.from_address(addr + 0x74).value
    if af == 0: continue
    ox = ctypes.c_float.from_address(addr + 0xa0).value
    oy = ctypes.c_float.from_address(addr + 0xa4).value
    oz = ctypes.c_float.from_address(addr + 0xa8).value
    if -1500 <= ox <= 700 and 3500 <= oz <= 4900 and -2000 <= oy <= 0:
        gap_objs.append(idx)
print("Gap obj indices:", gap_objs)
for r in range(140, 241, 20):
    while True:
        break
    line = []
    for idx in gap_objs:
        addr = obj_pool2 + idx * 0x260
        ox = ctypes.c_float.from_address(addr + 0xa0).value
        oy = ctypes.c_float.from_address(addr + 0xa4).value
        oz = ctypes.c_float.from_address(addr + 0xa8).value
        line.append(f"[{idx}]({ox:.0f},{oy:.0f},{oz:.0f})")
    print(f"  r={r:3d}: " + "  ".join(line[:8]))
    for _ in range(20): gj2.step_game(GamePad(0, 0, 0))
