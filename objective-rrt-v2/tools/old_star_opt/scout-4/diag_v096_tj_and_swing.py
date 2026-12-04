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

# 1) Test ACT_TRIPLE_JUMP (0x01000882) reach from (357,-1116,3929) @ yaw=-10788..-12500 with fv=36..52!
print("=== 1) Test ACT_TRIPLE_JUMP reach from (357,-1116,3929) @ yaw=-10788..-12500 ===")
for yaw0 in (-10788, -11500, -12000):
    for fv0 in (36.0, 42.0, 46.0, 48.0, 50.0):
        jp_gen.copy_to(st137, gj); sj.refresh_base()
        mb = sj.base + jp_core.JP["gMarioStates"]
        ctypes.c_float.from_address(mb + 0x3c).value = 400.0
        ctypes.c_float.from_address(mb + 0x40).value = -1116.0
        ctypes.c_float.from_address(mb + 0x44).value = 3929.0
        ctypes.c_float.from_address(mb + 0x54).value = float(fv0)
        ctypes.c_int16.from_address(mb + 0x2e).value = int(yaw0)
        ctypes.c_uint32.from_address(mb + 0x0c).value = 0x04000472 # ACT_DOUBLE_JUMP_LAND
        # Press A to Triple Jump!
        gj.step_game(GamePad(0x8000, -127, -78))
        a1, vy1, fv1 = sj.action, sj.vel[1], sj.fvel
        for k in range(2, 60):
            gj.step_game(GamePad(0x8000, -127, -78))
            if sj.pos[1] <= -1115.5:
                print(f"  TJ yaw={yaw0} fv0={fv0:4.1f} -> a1={a1:x} vy1={vy1:5.1f} fv1={fv1:5.2f} | +{k:2d}f pos=({sj.pos[0]:7.1f},{sj.pos[1]:7.1f},{sj.pos[2]:6.1f}) fv={sj.fvel:5.2f} act={sj.action:x}")
                break

# 2) Check ALL active objects in L15A1 with y in [-1600..-400] (regardless of x,z!)
print("\n=== 2) ALL active objects in L15A1 with y in [-1600..-400] ===")
jp_gen.copy_to(st137, gj); sj.refresh_base()
obj_pool = sj.base + jp_core.JP["gObjectPool"]
for idx in range(240):
    addr = obj_pool + idx * 0x260
    af = ctypes.c_int16.from_address(addr + 0x74).value
    if af == 0: continue
    ox = ctypes.c_float.from_address(addr + 0xa0).value
    oy = ctypes.c_float.from_address(addr + 0xa4).value
    oz = ctypes.c_float.from_address(addr + 0xa8).value
    beh = ctypes.c_uint32.from_address(addr + 0x20c).value
    if -1600 <= oy <= -400:
        print(f"  obj[{idx:3d}] beh={beh:08x} pos=({ox:7.1f},{oy:7.1f},{oz:6.1f})")

# 3) Check what floor/surface Mario stood on at r=124 -> r=125!
gj2 = jp_gen.create_game(); sj2 = jp_core.FastState(gj2, jp_core.JP)
for i in range(143102): gj2.step_game(p96_opt[i])
for r in range(1, 127):
    gj2.step_game(pus[116446 + r])
    if r in (123, 124, 125, 126):
        mb2 = sj2.base + jp_core.JP["gMarioStates"]
        fl_ptr = ctypes.c_uint32.from_address(mb2 + 0x68).value
        fy = ctypes.c_float.from_address(mb2 + 0x70).value
        print(f"  r={r}: pos=({sj2.pos[0]:.1f},{sj2.pos[1]:.1f},{sj2.pos[2]:.1f}) fy={fy:.1f} floor_ptr={fl_ptr:08x} act={sj2.action:08x}")
