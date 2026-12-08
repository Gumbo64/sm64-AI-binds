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
for r in range(1, 138): gj.step_game(pus[116446 + r])
st137 = jp_gen.copy(gj)

# 1) Check floor_y at y=-900 (above the y=-963 wall!) around x=200..960, z=3600..4100!
print("=== 1) Floor_y probed from y=-900 around x=240..960, z=3680..4040 ===")
for z in range(3680, 4080, 40):
    row = []
    for x in range(240, 1000, 60):
        jp_gen.copy_to(st137, gj); sj.refresh_base()
        mb = sj.base + jp_core.JP["gMarioStates"]
        ctypes.c_float.from_address(mb + 0x3c).value = float(x)
        ctypes.c_float.from_address(mb + 0x40).value = -900.0
        ctypes.c_float.from_address(mb + 0x44).value = float(z)
        gj.step_game(GamePad(0, 0, 0))
        fy = ctypes.c_float.from_address(mb + 0x70).value
        row.append(f"{int(fy):5d}")
    print(f"  z={z}: x=[240..960] -> {' '.join(row)}")

# 2) Check floor_y between x=-1300 and x=400, z=3800..4700 at y=-800 (are there ANY platforms/swings in the gap?!)
print("\n=== 2) Floor_y in the gap x=-1300..300, z=3800..4800 probed at y=-700 ===")
for z in range(3800, 4900, 100):
    row = []
    for x in range(-1300, 400, 150):
        jp_gen.copy_to(st137, gj); sj.refresh_base()
        mb = sj.base + jp_core.JP["gMarioStates"]
        ctypes.c_float.from_address(mb + 0x3c).value = float(x)
        ctypes.c_float.from_address(mb + 0x40).value = -700.0
        ctypes.c_float.from_address(mb + 0x44).value = float(z)
        gj.step_game(GamePad(0, 0, 0))
        fy = ctypes.c_float.from_address(mb + 0x70).value
        row.append(f"{int(fy):5d}" if fy > -2800 else "    .")
    print(f"  z={z}: x=[-1300..200] -> {' '.join(row)}")

# 3) Check what v096_opt.m64 actually did from f=143101..143824 (every 20 frames)!
print("\n=== 3) What did v096_opt.m64 do (r=1..723)? ===")
gj2 = jp_gen.create_game(); sj2 = jp_core.FastState(gj2, jp_core.JP)
for i in range(143102): gj2.step_game(p96_opt[i])
for r in range(1, min(725, len(p96_opt) - 143102)):
    gj2.step_game(p96_opt[143101 + r])
    if r % 25 == 0 or (sj2.action == 0x00001904) or (135 <= r <= 240 and r % 10 == 0):
        print(f"  r={r:3d} pos=({sj2.pos[0]:7.1f},{sj2.pos[1]:7.1f},{sj2.pos[2]:6.1f}) fv={sj2.fvel:5.2f} yaw={sj2.yaw:6d} act={sj2.action:08x}")
        if sj2.action == 0x00001904: break
