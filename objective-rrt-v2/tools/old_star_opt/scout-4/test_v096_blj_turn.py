import os, sys, math, ctypes, json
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
# Replay US V099 (u=119044) k=0..131
for k in range(130): g.step_game(us_pads[119044 + k])
st130 = jp_gen.copy(g)
print(f"At V099 k=130 on JP: pos={tuple(round(v,1) for v in sj.pos)} fv={sj.fvel:.2f} yaw={sj.yaw} lakyaw={sj.lakitu_yaw} act=0x{sj.action:x}")

def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

# Test 1: From k=130 (pos=(4212,-1833,2191), fv=-101.95, act=ACT_LONG_JUMP_LAND),
# do 1 or 2 more BLJ hops to get fv = -152 or -228, then release Z so Mario enters ACT_WALKING and turns IN PLACE to +23383!
print("\n=== Test 1: Check 1-2 more BLJ hops from k=130, then release Z -> ACT_WALKING turn in place! ===")
# Wait: at k=129->130, k=129 had pad=(a000,-78,-112) and k=130 had (2000,0,0) -> stayed at (4212,-1833,2191), fv=-101.95!
# Let's check what happens if we just release Z at k=130 (with stick toward +23383)!
for extra_hops in (0, 1, 2):
    jp_gen.copy_to(st130, g); sj.refresh_base()
    seq = []
    # Do extra BLJ hops using alternating (a000, -78, -112) and (2000, 0, 0)
    for h in range(extra_hops):
        # Need to hop on x=4213 or against void edge!
        p1 = GamePad(0xa000, -78, -112); g.step_game(p1); seq.append(p1)
        p2 = GamePad(0x2000, 0, 0); g.step_game(p2); seq.append(p2)
    print(f"\n  extra_hops={extra_hops}: pos={tuple(round(v,1) for v in sj.pos)} fv={sj.fvel:.2f} yaw={sj.yaw} act=0x{sj.action:x}")
    # Now release Z and hold stick toward +23383 for 10 frames!
    for f in range(12):
        sx, sy = stick_for_yaw(23383, sj.lakitu_yaw)
        p = GamePad(0, sx, sy); g.step_game(p); seq.append(p)
        print(f"    turn f={f:2d}: pos=({sj.pos[0]:7.1f},{sj.pos[1]:7.1f},{sj.pos[2]:7.1f}) fv={sj.fvel:7.2f} yaw={sj.yaw:6d} act=0x{sj.action:08x}")
        if sj.pos[1] < -2000: break
