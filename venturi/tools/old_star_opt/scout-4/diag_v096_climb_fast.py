import sys, math
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
for i in range(143102): gj.step_game(p96_opt[i])

print("=== v096_opt r=115..186 (how it got to the [269]/[270] ramp!) ===")
for r in range(1, 187):
    pad = p96_opt[143101 + r]
    gj.step_game(pad)
    if r == 183: st183 = jp_gen.copy(gj)
    if 115 <= r <= 186 and (r % 3 == 0 or r >= 170):
        print(f"  r={r:3d} btn={pad.button:04x} s=({pad.stick_x:4d},{pad.stick_y:4d}) pos=({sj.pos[0]:6.1f},{sj.pos[1]:7.1f},{sj.pos[2]:5.1f}) vy={sj.vel[1]:5.1f} fv={sj.fvel:5.2f} yaw={sj.yaw:6d} act={sj.action:08x}")

# Test from st183 (pos=(2644.7,-162.1,85.0), fv=44.48, ACT_DIVE_SLIDE!):
# Press A on r=184 -> ACT_FORWARD_ROLLOUT UP the ramp? Or keep diving up to (2980, +130, 295) and jump/backflip/sideflip straight onto pole (2680, 486, 295)!!
print("\n=== Test going all the way up [269]/[270] ramp from st183 -> reach y=+180..+214! ===")
jp_gen.copy_to(st183, gj); sj.refresh_base()
for k in range(1, 20):
    # Remember r=177..183 alternated B (0x4000, 126, -30) and neutral!
    # In r=183 Mario is in ACT_DIVE_SLIDE moving +x (yaw=17208)!
    p = GamePad(0x8000, 127, 0) if k == 1 else GamePad(0x4000 if k % 2 == 0 else 0, 127, -20)
    gj.step_game(p)
    print(f"  r={183+k:3d} pos=({sj.pos[0]:6.1f},{sj.pos[1]:6.1f},{sj.pos[2]:5.1f}) vy={sj.vel[1]:5.1f} fv={sj.fvel:5.2f} yaw={sj.yaw:6d} act={sj.action:08x}")
    if sj.pos[0] > 3120 or sj.pos[1] < -200: break
