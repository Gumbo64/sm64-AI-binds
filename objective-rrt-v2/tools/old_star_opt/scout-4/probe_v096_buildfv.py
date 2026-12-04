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
for i in range(143102):
    g.step_game(jp_pads[i])
for k in range(134):
    g.step_game(us_pads[116447 + k])
st134 = jp_gen.copy(g)

def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

# 1. Check how to loop fv up to 55..65 at (357, -1116, 3929) with yaw=-8192 on JP!
# Notice: after ACT_FORWARD_ROLLOUT lands in ACT_FREEFALL_LAND_STOP (0xc000232), pressing A+B (with A held from prev frame) does ACT_JUMP_KICK!
# Wait: after ACT_JUMP_KICK lands in ACT_FREEFALL_LAND (0x04000471), pressing B does ACT_DIVE (0x0188088a) -> wait: does ACT_DIVE cap fv to 48?
# What about pressing A -> ACT_DOUBLE_JUMP? No, that clears the wall.
# What about waiting 4 frames in ACT_FREEFALL_LAND -> ACT_FREEFALL_LAND_STOP? In ACT_FREEFALL_LAND with stick held, apply_landing_accel(0.98) reduces fv by 0.98/f!
# What about ACT_FREEFALL_LAND -> pressing B (when fv < 29 -> kick, when fv >= 29 -> ACT_DIVE) OR pressing Z (crouch slide)?
# WAIT: In ACT_FREEFALL_LAND_STOP (0xc000232), does it transition from ACT_FREEFALL_LAND after 4 frames ONLY if stick=0?!
# Let's check what happens on ACT_FREEFALL_LAND (0x04000471) with stick held vs stick=0 vs Z vs A vs B!
def test_from_ffland(fv0=51.15, yaw=-8192):
    print(f"=== Testing transitions from ACT_FREEFALL_LAND (fv={fv0}, yaw={yaw}) at (357,3929) ===")
    for name, pads_fn in [
        ("hold stick (mag=127)", lambda f, s: GamePad(0, *stick_for_yaw(yaw, s.lakitu_yaw, 127))),
        ("turn stick to -11600", lambda f, s: GamePad(0, *stick_for_yaw(-11600, s.lakitu_yaw, 127))),
        ("turn stick to +16384 (EAST)", lambda f, s: GamePad(0, *stick_for_yaw(16384, s.lakitu_yaw, 127))),
        ("press B (DIVE)", lambda f, s: GamePad(0x4000 if f==0 else 0, *stick_for_yaw(yaw, s.lakitu_yaw, 127))),
        ("press Z (CROUCH)", lambda f, s: GamePad(0x2000 if f==0 else 0, *stick_for_yaw(yaw, s.lakitu_yaw, 127))),
        ("stick=0 4f then A+B", lambda f, s: GamePad(0xc000 if f==4 else 0x8000, *(stick_for_yaw(yaw, s.lakitu_yaw, 55) if f==4 else (0,0)))),
        ("hold stick + A+B (f0=8000, f4=c000)", lambda f, s: GamePad(0xc000 if f==4 else 0x8000, *stick_for_yaw(yaw, s.lakitu_yaw, 127))),
    ]:
        jp_gen.copy_to(st134, g); sj.refresh_base()
        base = sj.base; m = jp_core.JP["gMarioStates"]
        yr = yaw * math.pi / 32768.0
        ctypes.c_float.from_address(base + m + 0x3c).value = 357.0
        ctypes.c_float.from_address(base + m + 0x40).value = -1116.0
        ctypes.c_float.from_address(base + m + 0x44).value = 3929.0
        ctypes.c_float.from_address(base + m + 0x48).value = fv0 * math.sin(yr)
        ctypes.c_float.from_address(base + m + 0x4c).value = 0.0
        ctypes.c_float.from_address(base + m + 0x50).value = fv0 * math.cos(yr)
        ctypes.c_float.from_address(base + m + 0x54).value = fv0
        ctypes.c_int16.from_address(base + m + 0x2e).value = yaw
        ctypes.c_uint32.from_address(base + m + 0x0c).value = 0x04000471
        ctypes.c_uint16.from_address(base + m + 0x18).value = 0
        ctypes.c_uint16.from_address(base + m + 0x1a).value = 0
        trace = []
        for f in range(6):
            g.step_game(pads_fn(f, sj))
            trace.append(f"f{f}:({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f}) fv={sj.fvel:.1f} y={sj.yaw} a=0x{sj.action:x}")
        print(f"  [{name}]")
        for t in trace: print("    ", t)

test_from_ffland()

# 2. Also check what happens when turning in ACT_WALKING from (357,-1116,3929) or (410,-1116,3929) at fv=51.5!
print("\n=== Check ACT_WALKING turn at (357,3929) fv=51.5 yaw=-8192 -> -11600 ===")
jp_gen.copy_to(st134, g); sj.refresh_base()
base = sj.base; m = jp_core.JP["gMarioStates"]
yaw = -8192; yr = yaw * math.pi / 32768.0
ctypes.c_float.from_address(base + m + 0x3c).value = 357.0
ctypes.c_float.from_address(base + m + 0x40).value = -1116.0
ctypes.c_float.from_address(base + m + 0x44).value = 3929.0
ctypes.c_float.from_address(base + m + 0x48).value = 51.5 * math.sin(yr)
ctypes.c_float.from_address(base + m + 0x4c).value = 0.0
ctypes.c_float.from_address(base + m + 0x50).value = 51.5 * math.cos(yr)
ctypes.c_float.from_address(base + m + 0x54).value = 51.5
ctypes.c_int16.from_address(base + m + 0x2e).value = yaw
ctypes.c_uint32.from_address(base + m + 0x0c).value = 0x04000440
for f in range(4):
    sx, sy = stick_for_yaw(-11600, sj.lakitu_yaw)
    g.step_game(GamePad(0, sx, sy))
    print(f"  f{f}: pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.2f} yaw={sj.yaw} act=0x{sj.action:x}")

# 3. Check if jumping from (357,-1116,3929) with ACT_DOUBLE_JUMP at yaw=-11600 ACTUALLY BONKS or NOT!
print("\n=== CRITICAL CHECK: ACT_DOUBLE_JUMP from (357,-1116,3929) with yaw=-11600 fv=51.5 ===")
jp_gen.copy_to(st134, g); sj.refresh_base()
base = sj.base; m = jp_core.JP["gMarioStates"]
ys = -11600; yr = ys * math.pi / 32768.0
ctypes.c_float.from_address(base + m + 0x3c).value = 357.0
ctypes.c_float.from_address(base + m + 0x40).value = -1116.0
ctypes.c_float.from_address(base + m + 0x44).value = 3929.0
ctypes.c_float.from_address(base + m + 0x48).value = 51.5 * math.sin(yr)
ctypes.c_float.from_address(base + m + 0x4c).value = 0.0
ctypes.c_float.from_address(base + m + 0x50).value = 51.5 * math.cos(yr)
ctypes.c_float.from_address(base + m + 0x54).value = 51.5
ctypes.c_int16.from_address(base + m + 0x2e).value = ys
ctypes.c_uint32.from_address(base + m + 0x0c).value = 0x04000471
ctypes.c_uint16.from_address(base + m + 0x18).value = 0
ctypes.c_uint16.from_address(base + m + 0x1a).value = 0
for f in range(5):
    sx, sy = stick_for_yaw(ys, sj.lakitu_yaw)
    g.step_game(GamePad(0x8000, sx, sy))
    print(f"  f{f}: pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.2f} vy={sj.vel[1]:.1f} yaw={sj.yaw} act=0x{sj.action:x}")
