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
for r in range(1, 148):
    gj.step_game(pus[116446 + r])
    if r == 117: st117 = jp_gen.copy(gj)
    if r in (143, 147):
        wptr = ctypes.c_uint32.from_address(sj.base + jp_core.JP["gMarioStates"] + 0x60).value
        if wptr:
            wb = sj.base + (wptr & 0x00ffffff)
            nx = ctypes.c_float.from_address(wb + 0x1c).value
            ny = ctypes.c_float.from_address(wb + 0x20).value
            nz = ctypes.c_float.from_address(wb + 0x24).value
            v1 = [ctypes.c_int16.from_address(wb + 0x0a + 2*k).value for k in range(3)]
            v2 = [ctypes.c_int16.from_address(wb + 0x10 + 2*k).value for k in range(3)]
            v3 = [ctypes.c_int16.from_address(wb + 0x16 + 2*k).value for k in range(3)]
            print(f"r={r} wall 0x{wptr:x}: normal=({nx:.2f},{ny:.2f},{nz:.2f}) v1={v1} v2={v2} v3={v3}")

# Also check WHY US r=147..164 stayed at (357, 3929) AND what floor exists at y=-1116 around x in [-1500..1000], z in [2900..4700]!
# Wait: test a TRUE Triple Jump from st117 -> walking/jumping along z=3100..3900 -> Triple Jump right near (357, -1116, 3929)!
# Check what max distance a Triple Jump from (357, -1116, 3929) at fv=48 reaches!
jp_gen.copy_to(st117, gj); sj.refresh_base()
# Inject Mario at (360, -1116, 3925) in ACT_DOUBLE_JUMP_LAND (0x04000472) with fv=32 and fv=48 just to measure pure JP jump physics across the 1708u gap!
for fv_test, act_test, label in [
    (32.0, 0x04000472, "TJ from walk fv=32"),
    (40.0, 0x04000472, "TJ from fv=40"),
    (48.0, 0x04000472, "TJ from fv=48"),
    (48.0, 0x04000471, "DJ from fv=48"),
    (51.2, 0x04000471, "DJ from fv=51.2 (US)"),
]:
    jp_gen.copy_to(st117, gj); sj.refresh_base()
    mb = sj.base + jp_core.JP["gMarioStates"]
    ctypes.c_float.from_address(mb + 0x3c).value = 365.0
    ctypes.c_float.from_address(mb + 0x40).value = -1116.0
    ctypes.c_float.from_address(mb + 0x44).value = 3925.0
    ctypes.c_float.from_address(mb + 0x54).value = fv_test
    ctypes.c_int16.from_address(mb + 0x2e).value = -10788
    ctypes.c_uint32.from_address(mb + 0x0c).value = act_test
    best_x = 9999; land_info = None
    for k in range(60):
        # Hold A for 33f, kick at 33, then hold stick!
        b = 0x8000 if k < 33 else (0xC000 if k == 33 else 0)
        gj.step_game(GamePad(b, -126, -67))
        if k == 0: a0 = sj.action; fv0 = sj.fvel; vy0 = ctypes.c_float.from_address(mb + 0x4c).value
        if sj.pos[1] >= -1120.0 and sj.pos[0] < best_x:
            best_x = sj.pos[0]; bp = (k, sj.pos, sj.fvel)
        if k > 15 and -1120 <= sj.pos[1] <= -1110 and sj.pos[0] < -950 and (sj.action & 0x800) == 0:
            land_info = (k, sj.pos, sj.fvel); break
    print(f"  [{label:20s}]: launch a=0x{a0:x} fv={fv0:.1f} vy={vy0:.1f} -> best_x@y>=-1120={best_x:7.1f} land={land_info}")
