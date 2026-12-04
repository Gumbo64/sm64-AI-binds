import sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
for i in range(143102): gj.step_game(p96_opt[i])

print("=== v096_opt r=35..560 detailed (every 10f + key jumps) ===")
for r in range(1, 560):
    gj.step_game(p96_opt[143101 + r])
    if r >= 35 and (r % 10 == 0 or (245 <= r <= 275 and r % 5 == 0)):
        print(f"  r={r:3d} pos=({sj.pos[0]:7.1f},{sj.pos[1]:7.1f},{sj.pos[2]:6.1f}) vy={sj.vel[1]:5.1f} fv={sj.fvel:7.2f} yaw={sj.yaw:6d} act={sj.action:08x}")

# Also dump ALL objects with y > 0 (upper RR!) to see all elevators / platforms!
print("\n=== Upper L15A1 objects (y > -200, x in [-2500..3200], z in [-600..600]) ===")
obj_pool = sj.base + jp_core.JP["gObjectPool"]
for idx in range(240):
    addr = obj_pool + idx * 0x260
    af = ctypes.c_int16.from_address(addr + 0x74).value
    if af == 0: continue
    ox = ctypes.c_float.from_address(addr + 0xa0).value
    oy = ctypes.c_float.from_address(addr + 0xa4).value
    oz = ctypes.c_float.from_address(addr + 0xa8).value
    beh = ctypes.c_uint32.from_address(addr + 0x20c).value
    if oy > -200 and -2500 <= ox <= 3200 and -600 <= oz <= 600:
        print(f"  obj[{idx:3d}] beh={beh:08x} pos=({ox:7.1f},{oy:7.1f},{oz:6.1f})")
