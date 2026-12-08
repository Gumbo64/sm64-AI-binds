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
sts = {}
for r in range(1, 140):
    gj.step_game(pus[116446 + r])
    if 116 <= r <= 138: sts[r] = jp_gen.copy(gj)

# First: pure physics check — from (460, -1116, 3860) with a RISING EDGE of A (0 then 0x8000!), does TJ (fv=32/40/48) or DJ (fv=48) clear the y=-963 fence AND land on (-1205, -1116, 4619)?!
print("=== Pure reach test from (460,-1116,3860) OVER the y=-963 fence ===")
for x0, z0, fv0, act0, label in [
    (460.0, 3860.0, 32.0, 0x04000472, "TJ walk fv=32 @ x=460"),
    (460.0, 3860.0, 42.0, 0x04000472, "TJ fv=42 @ x=460"),
    (460.0, 3860.0, 48.0, 0x04000472, "TJ fv=48 @ x=460"),
    (420.0, 3885.0, 48.0, 0x04000471, "DJ fv=48 @ x=420"),
    (460.0, 3860.0, 48.0, 0x04000471, "DJ fv=48 @ x=460"),
]:
    jp_gen.copy_to(sts[124], gj); sj.refresh_base()
    # Step 1 idle frame so prev_button has A=0 (guarantees rising edge!)
    gj.step_game(GamePad(0, 0, 0))
    mb = sj.base + jp_core.JP["gMarioStates"]
    ctypes.c_float.from_address(mb + 0x3c).value = x0
    ctypes.c_float.from_address(mb + 0x40).value = -1116.0
    ctypes.c_float.from_address(mb + 0x44).value = z0
    ctypes.c_float.from_address(mb + 0x54).value = fv0
    ctypes.c_int16.from_address(mb + 0x2e).value = -10788
    ctypes.c_uint32.from_address(mb + 0x0c).value = act0
    land = None; min_d = 1e9; best_p = None
    for k in range(65):
        b = 0x8000 if k < 34 else (0xC000 if k == 34 else 0)
        gj.step_game(GamePad(b, -126, -67))
        if k == 0: a0 = sj.action; f_l = sj.fvel; vy_l = ctypes.c_float.from_address(mb + 0x4c).value
        if k > 15:
            d = math.dist(sj.pos, (-1205.1, -1116.0, 4619.0))
            if d < min_d: min_d = d; best_p = (k, tuple(round(v,1) for v in sj.pos))
            if -1120 <= sj.pos[1] <= -1110 and sj.pos[0] < -950 and (sj.action & 0x800) == 0:
                land = (k, tuple(round(v,1) for v in sj.pos), round(sj.fvel,1), hex(sj.action)); break
    print(f"  [{label:22s}]: a=0x{a0:x} fv={f_l:.1f} vy={vy_l:.1f} -> min_d={min_d:6.1f}@{best_p} LAND={land}")
