import sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
for i in range(143102): gj.step_game(p96_opt[i])

print("=== 1) v096_opt r=170..215 (the r=180 slope!) ===")
for r in range(1, 562):
    pad = p96_opt[143101 + r]
    gj.step_game(pad)
    if 170 <= r <= 205 or 530 <= r <= 558:
        mb = sj.base + jp_core.JP["gMarioStates"]
        fy = ctypes.c_float.from_address(mb + 0x70).value
        if r == 530:
            print("\n=== 2) v096_opt r=530..558 (how it turned yaw & flew to star!) ===")
        print(f"  r={r:3d} btn={pad.button:04x} s=({pad.stick_x:4d},{pad.stick_y:4d}) "
              f"pos=({sj.pos[0]:7.1f},{sj.pos[1]:7.1f},{sj.pos[2]:6.1f}) fy={fy:7.1f} "
              f"vy={sj.vel[1]:5.1f} fv={sj.fvel:7.2f} yaw={sj.yaw:6d} act={sj.action:08x}")
