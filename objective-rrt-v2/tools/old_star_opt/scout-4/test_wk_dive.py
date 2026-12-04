import os, sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
V096_M64 = f"{ROOT}/runs/old_star_opt/coin100-runner/v096_opt.m64"
_, jp_pads = jp_core.load_m64(V096_M64)
_, us_pads = jp_core.load_m64(jp_core.US_M64)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game()
sj = jp_core.FastState(g, jp_core.JP)
for i in range(143102): g.step_game(jp_pads[i])
for k in range(134): g.step_game(us_pads[116447 + k])
st = jp_gen.copy(g)

def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

# Test 1: Does a normal JUMP/DOUBLE_JUMP/TRIPLE_JUMP at (400, -1116, 3900) hit the z=5400..6000 slope?
# First check what yaw ACT_AIR_HIT_WALL -> A+B gives off x=357 wall and z=3929 wall!
for name, x0, z0, ys in [("x=357 wall", 357.0, 3850.0, -16000), ("z=3929 wall", 450.0, 3929.0, 0)]:
    jp_gen.copy_to(st, g); sj.refresh_base()
    base = sj.base; m = jp_core.JP["gMarioStates"]
    yr = ys * math.pi / 32768.0
    ctypes.c_float.from_address(base + m + 0x3c).value = x0
    ctypes.c_float.from_address(base + m + 0x40).value = -1050.0
    ctypes.c_float.from_address(base + m + 0x44).value = z0
    ctypes.c_float.from_address(base + m + 0x48).value = 40.0 * math.sin(yr)
    ctypes.c_float.from_address(base + m + 0x4c).value = 10.0
    ctypes.c_float.from_address(base + m + 0x50).value = 40.0 * math.cos(yr)
    ctypes.c_float.from_address(base + m + 0x54).value = 40.0
    ctypes.c_int16.from_address(base + m + 0x2e).value = ys
    ctypes.c_uint32.from_address(base + m + 0x0c).value = 0x03000881 # DJ into wall -> ACT_AIR_HIT_WALL
    sx, sy = stick_for_yaw(ys, sj.lakitu_yaw)
    g.step_game(GamePad(0, sx, sy))
    print(f"{name} f0: act=0x{sj.action:x} yaw={sj.yaw} fv={sj.fvel:.1f} pos={tuple(round(v,1) for v in sj.pos)}")
    sx, sy = stick_for_yaw(-11900, sj.lakitu_yaw)
    g.step_game(GamePad(0xc000, sx, sy))
    print(f"{name} f1 (A+B stick=-11900): act=0x{sj.action:x} yaw={sj.yaw} fv={sj.fvel:.1f} vy={sj.vel[1]:.1f} pos={tuple(round(v,1) for v in sj.pos)}")

# Test 2: Check our REAL-GAMEPAD k=130 -> free-DJ -> TRIPLE_JUMP -> Frame-1 DIVE landing on z=5400..6000 slope!
# Remember from diag_free_dj.py: from k=130 holding (-114, -56), we got DJL at (422, 3895) or (357, 3929) with fv=33.4!
# Even simpler: from k=125..135, what if we do TRIPLE_JUMP (fv_djl=33.4) -> Frame-1 DIVE -> aim at (-1400, -1569, 5800) or (-1400, -1409, 5600)?!
print("\n=== Test 2: Normal real-gamepad fv_djl=33.4 TRIPLE_JUMP -> Frame-1 DIVE aiming at (-1400, -1250..-1700, 5400..6000) ===")
for x0, z0 in [(435.0, 3895.0), (450.0, 3880.0)]:
    for ys in range(-8000, -11600, -300):
        jp_gen.copy_to(st, g); sj.refresh_base()
        base = sj.base; m = jp_core.JP["gMarioStates"]
        yr = ys * math.pi / 32768.0
        ctypes.c_float.from_address(base + m + 0x3c).value = x0
        ctypes.c_float.from_address(base + m + 0x40).value = -1116.0
        ctypes.c_float.from_address(base + m + 0x44).value = z0
        ctypes.c_float.from_address(base + m + 0x48).value = 33.4 * math.sin(yr)
        ctypes.c_float.from_address(base + m + 0x4c).value = 0.0
        ctypes.c_float.from_address(base + m + 0x50).value = 33.4 * math.cos(yr)
        ctypes.c_float.from_address(base + m + 0x54).value = 33.4
        ctypes.c_int16.from_address(base + m + 0x2e).value = ys
        ctypes.c_uint32.from_address(base + m + 0x0c).value = 0x04000472
        ctypes.c_uint16.from_address(base + m + 0x18).value = 0
        ctypes.c_uint16.from_address(base + m + 0x1a).value = 0
        sx, sy = stick_for_yaw(ys, sj.lakitu_yaw)
        g.step_game(GamePad(0x8000, sx, sy))
        if sj.action != 0x01000882: continue
        g.step_game(GamePad(0xc000, sx, sy))
        for f in range(2, 60):
            g.step_game(GamePad(0x8000, sx, sy))
            p = sj.pos
            fh = ctypes.c_float.from_address(base + m + 0x70).value
            if p[0] <= -1180 and fh > -2500 and p[1] <= fh + 5:
                print(f"  LANDED ON SLOPE!! x0={x0:.0f} ys={ys} f={f} pos=({p[0]:.1f},{p[1]:.1f},{p[2]:.1f}) fh={fh:.0f} act=0x{sj.action:x} fv={sj.fvel:.1f}")
                break
            if p[1] < -2500 or sj.action == 0x10208b0: break
