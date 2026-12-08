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
for k in range(130): g.step_game(us_pads[119044 + k])
st129 = jp_gen.copy(g)

def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

# Test A: idle f=0..4 with (0,0), then f=5..12 with stick toward +23383!
print("=== Test A: idle 5f (stick=0) then stick toward +23383 (ACT_WALKING!) ===")
jp_gen.copy_to(st129, g); sj.refresh_base()
for f in range(5):
    g.step_game(GamePad(0, 0, 0))
for f in range(5, 16):
    sx, sy = stick_for_yaw(23383, sj.lakitu_yaw, 127)
    g.step_game(GamePad(0, sx, sy))
    print(f"  f={f:2d}: pos=({sj.pos[0]:8.2f},{sj.pos[1]:7.1f},{sj.pos[2]:7.1f}) fv={sj.fvel:7.2f} yaw={sj.yaw:6d} act=0x{sj.action:08x}")

# Test B: What if we keep Z=0, stick=0 for 4f, then on f=4..12 hold small stick (mag=20) toward +23383 (so it turns yaw in ACT_WALKING without pushing x>=4212)?
print("\n=== Test B: What if fv=-220 at (4211.95,-1833,2191), idle 5f, then turn to +23383 in ACT_WALKING and Z+A?! ===")
jp_gen.copy_to(st129, g); sj.refresh_base()
base = sj.base; m = jp_core.JP["gMarioStates"]
ctypes.c_float.from_address(base + m + 0x54).value = -220.0
for f in range(5):
    g.step_game(GamePad(0, 0, 0))
for f in range(5, 14):
    sx, sy = stick_for_yaw(23383, sj.lakitu_yaw, 127)
    btn = 0xa000 if (f >= 10 and abs(sj.yaw - 23383) < 1200) else 0
    g.step_game(GamePad(btn, sx, sy))
    print(f"  f={f:2d}: btn={btn:04x} pos=({sj.pos[0]:8.2f},{sj.pos[1]:7.1f},{sj.pos[2]:7.1f}) fv={sj.fvel:7.2f} yaw={sj.yaw:6d} act=0x{sj.action:08x}")
    if sj.action == 0x03000888: break

# Test C: Check HOW V099 can reach fv = -220..-250 at x=4212, y=-1833, z=2191!
# Look at V099 k=127..129:
# k=127: pos=(4212.8,-1833,2185.5), fv=-68.74
# k=128: pos=(4212.0005,-1860,2254.4), fv=-68.74
# k=129: pos=(4211.998,-1833,2191.0), fv=-101.95
# Notice: if we start the BLJ 100u FURTHER NORTH (at z=1860 instead of z=1917!) or do 1 more hop at k=119..128!
# Check how early we can land on y=-1860 during V099 k=95..118!
print("\n=== Test C: Check V099 k=110..128 exact (z, fv, act) ===")
g2 = jp_gen.create_game(); sj2 = jp_core.FastState(g2, jp_core.JP)
for i in range(143102): g2.step_game(jp_pads[i])
for k in range(131):
    p = us_pads[119044 + k]
    g2.step_game(p)
    if 112 <= k <= 130:
        print(f"  k={k:3d} pad=({p.button:04x},{p.stick_x:4d},{p.stick_y:4d}) pos=({sj2.pos[0]:9.4f},{sj2.pos[1]:7.1f},{sj2.pos[2]:7.2f}) fv={sj2.fvel:7.2f} act=0x{sj2.action:x}")
