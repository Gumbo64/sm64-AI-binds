import sys, math
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
for i in range(143102): gj.step_game(p96_opt[i])
for r in range(1, 120): gj.step_game(pus[116446 + r])
st119 = jp_gen.copy(gj)

print("=== US inputs on JP r=120..155 ===")
for r in range(120, 156):
    pad = pus[116446 + r]
    gj.step_game(pad)
    print(f"r={r:3d} pad=({pad.button:04x},{pad.stick_x:4d},{pad.stick_y:4d}) "
          f"pos=({sj.pos[0]:6.1f},{sj.pos[1]:7.1f},{sj.pos[2]:6.1f}) "
          f"fv={sj.fvel:5.2f} yaw={sj.yaw:6d} act={sj.action:08x}")

# Test 1: simply replace stick with (-128,-128) starting at r0 in [133..138], keeping US buttons!
print("\n=== Test 1: override stick=(-128,-128) from r0..164 with US buttons ===")
for r0 in range(128, 139):
    jp_gen.copy_to(st119, gj); sj.refresh_base()
    for r in range(120, 166):
        pad = pus[116446 + r]
        if r >= r0:
            pad = GamePad(pad.button, -128, -128)
        gj.step_game(pad)
        if r in (138, 146, 147, 153, 154, 163, 164):
            pass
    # check state at r=164 and trace if fv > 40
    jp_gen.copy_to(st119, gj); sj.refresh_base()
    max_fv147 = 0.0
    hist = []
    for r in range(120, 166):
        pad = pus[116446 + r]
        if r >= r0:
            pad = GamePad(pad.button, -128, -128)
        gj.step_game(pad)
        if r in (137, 138, 147, 153, 154, 164):
            hist.append((r, round(sj.pos[0],1), round(sj.pos[1],1), round(sj.pos[2],1), round(sj.fvel,2), sj.yaw, f"{sj.action:x}"))
    print(f"r0={r0}:")
    for h in hist:
        print(f"  r={h[0]} pos=({h[1]},{h[2]},{h[3]}) fv={h[4]} yaw={h[5]} act={h[6]}")
