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

# Test if ACT_DOUBLE_JUMP_LAND (yaw=-2000, fv=41.0) + A with stick at -11900 snaps faceAngle[1] to -11900!
base = sj.base; m = jp_core.JP["gMarioStates"]
ctypes.c_float.from_address(base + m + 0x3c).value = 428.0
ctypes.c_float.from_address(base + m + 0x40).value = -1116.0
ctypes.c_float.from_address(base + m + 0x44).value = 3900.0
ctypes.c_float.from_address(base + m + 0x48).value = 0.0
ctypes.c_float.from_address(base + m + 0x4c).value = 0.0
ctypes.c_float.from_address(base + m + 0x50).value = 41.0
ctypes.c_float.from_address(base + m + 0x54).value = 41.0
ctypes.c_int16.from_address(base + m + 0x2e).value = -2000
ctypes.c_uint32.from_address(base + m + 0x0c).value = 0x04000472
ctypes.c_uint16.from_address(base + m + 0x18).value = 0
ctypes.c_uint16.from_address(base + m + 0x1a).value = 0

sx, sy = stick_for_yaw(-11900, sj.lakitu_yaw)
g.step_game(GamePad(0x8000, sx, sy))
print(f"After A from DJL (pre_yaw=-2000, stick=-11900): act=0x{sj.action:x} yaw={sj.yaw} fv={sj.fvel:.2f} vy={sj.vel[1]:.1f}")

# Also test ACT_FREEFALL_LAND -> ACT_DOUBLE_JUMP yaw snap!
jp_gen.copy_to(st, g); sj.refresh_base()
ctypes.c_float.from_address(base + m + 0x3c).value = 922.0
ctypes.c_float.from_address(base + m + 0x40).value = -1116.0
ctypes.c_float.from_address(base + m + 0x44).value = 3287.0
ctypes.c_float.from_address(base + m + 0x54).value = 47.0
ctypes.c_int16.from_address(base + m + 0x2e).value = -1022
ctypes.c_uint32.from_address(base + m + 0x0c).value = 0x04000471
ctypes.c_uint16.from_address(base + m + 0x18).value = 0
ctypes.c_uint16.from_address(base + m + 0x1a).value = 0
sx, sy = stick_for_yaw(-7000, sj.lakitu_yaw)
g.step_game(GamePad(0x8000, sx, sy))
print(f"After A from FFL (pre_yaw=-1022, stick=-7000): act=0x{sj.action:x} yaw={sj.yaw} fv={sj.fvel:.2f} vy={sj.vel[1]:.1f}")

# Also test: DOES ACT_DOUBLE_JUMP from (922, -1116, 3287) at k=123 with fv=45.28 reach fv>=40.5?
# Wait: what is max fv in ACT_DOUBLE_JUMP from k=123 if we press A at k=123?
jp_gen.copy_to(st, g); sj.refresh_base()
g2 = jp_gen.create_game(); sj2 = jp_core.FastState(g2, jp_core.JP)
for i in range(143102): g2.step_game(jp_pads[i])
for k in range(123): g2.step_game(us_pads[116447 + k])
print(f"\nReal k=123: pos={tuple(round(v,1) for v in sj2.pos)} fv={sj2.fvel:.2f} yaw={sj2.yaw} act=0x{sj2.action:x}")
sx, sy = stick_for_yaw(sj2.yaw, sj2.lakitu_yaw)
g2.step_game(GamePad(0x8000, sx, sy))
print(f"  DJ f0: pos={tuple(round(v,1) for v in sj2.pos)} fv={sj2.fvel:.2f} vy={sj2.vel[1]:.1f} act=0x{sj2.action:x}")
for f in range(1, 35):
    if sj2.action != 0x03000881: break
    sx, sy = stick_for_yaw(sj2.yaw, sj2.lakitu_yaw)
    g2.step_game(GamePad(0x8000, sx, sy))
print(f"  DJ land f={f}: pos={tuple(round(v,1) for v in sj2.pos)} fv={sj2.fvel:.2f} act=0x{sj2.action:x}")
