import sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
for i in range(143102): gj.step_game(p96_opt[i])

# PART 1: Inspect r=204..292 of v096_opt (pole climb + jump + dive + rollout -> obj[118] touch at r=291)!
print("=== PART 1: v096_opt r=204..292 (pole climb -> obj[118] activation!) ===")
for r in range(1, 293):
    pad = p96_opt[143101 + r]
    gj.step_game(pad)
    if r == 215: st215 = jp_gen.copy(gj)
    if r == 240: st240 = jp_gen.copy(gj)
    if r in (204, 210, 215, 220, 225, 230, 235, 240, 244, 245, 246, 247, 248, 249, 250, 258, 259, 260, 271, 272, 273, 274, 275, 288, 289, 290, 291):
        print(f"  r={r:3d} btn={pad.button:04x} s=({pad.stick_x:4d},{pad.stick_y:4d}) pos=({sj.pos[0]:6.1f},{sj.pos[1]:6.1f},{sj.pos[2]:6.1f}) vy={sj.vel[1]:5.1f} fv={sj.fvel:5.2f} yaw={sj.yaw:6d} act={sj.action:08x}")

# Test cutting k_cut frames out of pole climb (r=220..244) and replaying r=245..292 shifted by -k_cut!
print("\n=== Test jumping off pole k_cut frames EARLIER (replay r=245..295 shifted!) ===")
for k_cut in range(1, 26):
    jp_gen.copy_to(st215, gj); sj.refresh_base()
    # Replay 216..(244 - k_cut), then jump straight to 245..295!
    r_split = 244 - k_cut
    for r in range(216, r_split + 1):
        gj.step_game(p96_opt[143101 + r])
    # Wait: need pole yaw to reach 15360 before jumping off! Check if yaw is right or turn faster:
    op = sj.base + jp_core.JP["gObjectPool"]
    a118 = op + 118 * 0x260
    y0_118 = ctypes.c_float.from_address(a118 + 0xa4).value
    trig = None
    for idx_r in range(245, 298):
        gj.step_game(p96_opt[143101 + idx_r])
        ny = ctypes.c_float.from_address(a118 + 0xa4).value
        if abs(ny - y0_118) > 0.1 and trig is None:
            trig = (r_split + (idx_r - 244), round(sj.pos[0],1), round(sj.pos[1],1), round(sj.pos[2],1))
            break
    if trig:
        print(f"  k_cut={k_cut:2d}: *** obj[118] TRIGGERED AT r={trig[0]} ({trig[0]-291:+d}f!!) M=({trig[1]},{trig[2]},{trig[3]}) ***")
