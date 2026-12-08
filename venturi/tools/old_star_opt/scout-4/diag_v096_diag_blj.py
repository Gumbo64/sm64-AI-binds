import sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
for i in range(143102): gj.step_game(p96_opt[i])
for r in range(1, 505): gj.step_game(p96_opt[143101 + r])
st504 = jp_gen.copy(gj)

SX, SY, SZ = -5739.1, -885.2, 4954.3

# Check exact carpet extent at r=505:
for x0 in (-1050, -1000, -1100):
    for z0 in (-280, -240, -160):
        jp_gen.copy_to(st504, gj); sj.refresh_base()
        mb = sj.base + jp_core.JP["gMarioStates"]
        ctypes.c_float.from_address(mb + 0x3c).value = float(x0)
        ctypes.c_float.from_address(mb + 0x40).value = 1650.0
        ctypes.c_float.from_address(mb + 0x44).value = float(z0)
        gj.step_game(GamePad(0, 0, 0))
        fy = ctypes.c_float.from_address(mb + 0x70).value
        print(f"  r=505 ({x0},{z0}): fy={fy:.1f}")

# Trace yaw0=25200 from (-1050, 1652, -260) for n_pumps=5, 6, 7 (holding forward stick (127,0) or (-127,0) during pump to build speed!)
for n_pumps in (5, 6, 7):
    jp_gen.copy_to(st504, gj); sj.refresh_base()
    mb = sj.base + jp_core.JP["gMarioStates"]
    ctypes.c_float.from_address(mb + 0x3c).value = -1050.0
    ctypes.c_float.from_address(mb + 0x40).value = 1652.0
    ctypes.c_float.from_address(mb + 0x44).value = -260.0
    ctypes.c_float.from_address(mb + 0x54).value = -16.0
    ctypes.c_int16.from_address(mb + 0x2e).value = 25200
    ctypes.c_uint32.from_address(mb + 0x0c).value = 0x00000479
    print(f"\n=== Trace n_pumps={n_pumps}, yaw=25200 ===")
    for k in range(1, 62):
        if k <= n_pumps * 2 and sj.action == 0x00000479:
            btn = 0xa000 if (k % 2 == 1) else 0x2000
            gj.step_game(GamePad(btn, 0, 0))
        else:
            gj.step_game(GamePad(0, 0, 0))
        if k <= 16 or abs(sj.pos[1] - SY) < 150 or sj.stars >= 92:
            d = math.sqrt((sj.pos[0]-SX)**2 + (sj.pos[1]-SY)**2 + (sj.pos[2]-SZ)**2)
            print(f"  r={504+k:3d} pos=({sj.pos[0]:7.1f},{sj.pos[1]:7.1f},{sj.pos[2]:6.1f}) fv={sj.fvel:7.2f} act={sj.action:08x} d={d:.0f} st={sj.stars}")
        if sj.stars >= 92 or sj.pos[1] < -1100: break
