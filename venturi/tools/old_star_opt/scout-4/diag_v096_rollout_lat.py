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
for r in range(1, 138):
    pad = pus[116446 + r]
    if r >= 129:
        pad = GamePad(pad.button, -128, -128)
    gj.step_game(pad)
st137 = jp_gen.copy(gj)

print("=== Test all 16 stick directions held on r=138..146 ===")
for ang_deg in range(0, 360, 22):
    sx = int(round(127 * math.cos(math.radians(ang_deg))))
    sy = int(round(127 * math.sin(math.radians(ang_deg))))
    jp_gen.copy_to(st137, gj); sj.refresh_base()
    p147 = None
    for r in range(138, 155):
        pad_us = pus[116446 + r]
        if r <= 146:
            gj.step_game(GamePad(pad_us.button, sx, sy))
        else:
            gj.step_game(GamePad(pad_us.button, -128, -128))
        if r == 147:
            p147 = (round(sj.pos[0],1), round(sj.pos[1],1), round(sj.pos[2],1), round(sj.fvel,2), sj.yaw)
    print(f"ang={ang_deg:3d} s=({sx:4d},{sy:4d}) | r147={p147} | r154=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.2f} act={sj.action:x}")
