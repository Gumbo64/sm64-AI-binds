import os, sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, v95_pads = jp_core.load_m64(f"{ROOT}/tools/jp_port/chain/v095.m64")
_, v96_pads = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/coin100-runner/v096_opt.m64")

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game()
sj = jp_core.FastState(g, jp_core.JP)

for i in range(143102): g.step_game(v96_pads[i])
for k in range(308): g.step_game(v95_pads[142044 + k])

# Ride s118 to k=405, saving snapshots at k=405, 415, 420, 425, 430, 435
sts = {}
for k in range(308, 445):
    if k in (405, 412, 418, 422, 426, 430, 435):
        sts[k] = jp_gen.copy(g)
    g.step_game(GamePad(0, 0, 0))

def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

# Test BLJ on s118 at k=412..435!
# Face +x (yaw=16384), crouch (Z) + walk slightly, then alternate Z+A with stick=-x (backward!) to BLJ against x=-580 wall!
print("=== Testing BLJ on s118 at k=412..435 ===")
for ks in (412, 418, 422, 426, 430):
    jp_gen.copy_to(sts[ks], g); sj.refresh_base()
    # Step 1: Turn to face +x (yaw=16384) and get tiny positive fv so Z+A triggers ACT_LONG_JUMP!
    # Wait: ACT_LONG_JUMP requires fv > 10.0 and Z+A while walking/crouch-sliding!
    for f in range(8):
        sx, sy = stick_for_yaw(16384, sj.lakitu_yaw)
        g.step_game(GamePad(0, sx, sy))
    # Now do Z+A on frame 0 to start long jump, then hold backward (-x = -16384) and mash A+Z!
    min_fv = 0.0
    blj_log = []
    for f in range(40):
        if f == 0:
            sx, sy = stick_for_yaw(16384, sj.lakitu_yaw)
            g.step_game(GamePad(0xA000, sx, sy))
        else:
            sx, sy = stick_for_yaw(-16384, sj.lakitu_yaw)
            # Mash A+Z whenever grounded or about to land
            btn = 0xA000 if (f % 2 == 0) else 0x2000
            g.step_game(GamePad(btn, sx, sy))
        if sj.fvel < min_fv:
            min_fv = sj.fvel
        if sj.fvel < -20 or f < 10 or (f % 5 == 0):
            p = sj.pos
            blj_log.append(f"f{f}:({p[0]:.0f},{p[1]:.0f},{p[2]:.0f},fv={sj.fvel:.1f},a={sj.action&0xfff:03x})")
        if sj.pos[1] < 500: break
    print(f"ks={ks} min_fv={min_fv:.1f}:")
    for s in blj_log[:14]:
        print("  ", s)
