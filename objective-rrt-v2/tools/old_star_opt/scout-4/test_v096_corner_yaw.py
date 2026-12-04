import os, sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
for i in range(143102): gj.step_game(p96_opt[i])
for r in range(1, 147):
    gj.step_game(pus[116446 + r])
    if r == 146: st146 = jp_gen.copy(gj)

# 1) Test EVERY yaw from -12000 to -4000 at r=146->147 hitting the (357, 3929) corner on JP!
print("=== JP Corner wall-speed preservation test at r=146->147 (US yaw=-10788 lost fv -> 0) ===")
for yw in range(-12000, -3500, 500):
    jp_gen.copy_to(st146, gj); sj.refresh_base()
    mb = sj.base + jp_core.JP["gMarioStates"]
    ctypes.c_int16.from_address(mb + 0x2e).value = yw
    gj.step_game(pus[116446 + 147])
    print(f"  yaw={yw:6d}: pos=({sj.pos[0]:6.1f},{sj.pos[1]:7.1f},{sj.pos[2]:6.1f}) fv={sj.fvel:5.2f} act=0x{sj.action:x}")

# 2) Also test WHAT happened on JP if we just tweak stick at r=125..146 to hit (357, 3929) from a different yaw (e.g. -8192 = -45 deg!)
#    Wait: ALSO check r=147->153 in ACT_FORWARD_ROLLOUT AND r=154->164 in ACT_JUMP_KICK at yaw=-8192 on JP!
print("\n=== Test holding yaw=-8192 (-45 deg) across r=146..165 on JP ===")
jp_gen.copy_to(st146, gj); sj.refresh_base()
mb = sj.base + jp_core.JP["gMarioStates"]
ctypes.c_int16.from_address(mb + 0x2e).value = -8192
for r in range(147, 166):
    gj.step_game(pus[116446 + r])
    print(f"  r={r:3d}: pos=({sj.pos[0]:6.1f},{sj.pos[1]:7.1f},{sj.pos[2]:6.1f}) fv={sj.fvel:5.2f} yaw={sj.yaw:6d} act=0x{sj.action:x}")
