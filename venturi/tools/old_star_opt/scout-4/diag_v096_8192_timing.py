import os, sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
for i in range(143102): gj.step_game(p96_opt[i])
sts = {}
for r in range(1, 137):
    gj.step_game(pus[116446 + r])
    if 132 <= r <= 136: sts[r] = jp_gen.copy(gj)

# Print what happens when we switch stick to (-128,-128) at r=134 or 135 and replay US buttons (0x4000 @ 137, 0xC000 @ 138..160, etc.)!
for r_sw in (133, 134, 135):
    print(f"\n=== Switch to (-128,-128) at r={r_sw}, replay exact US buttons ===")
    jp_gen.copy_to(sts[r_sw - 1], gj); sj.refresh_base()
    for r in range(r_sw, 166):
        b = pus[116446 + r].button
        gj.step_game(GamePad(b, -128, -128))
        if r in (r_sw, 136, 137, 138, 145, 146, 147, 152, 153, 154, 163, 164, 165):
            print(f"  r={r:3d} b={b:#06x}: pos=({sj.pos[0]:6.1f},{sj.pos[1]:7.1f},{sj.pos[2]:6.1f}) fv={sj.fvel:5.2f} yaw={sj.yaw:6d} a=0x{sj.action:x}")

# ALSO test T1 (r=136 walk (-128,-128) -> r=137 Dive -> r=147 land -> r=148 Rollout) with neutral/slight-back stick on r=153..155 so Mario stays inside corner at y=-990!
print("\n=== T1 with r=154..155 neutral/back stick to prevent clipping over y=-990 ===")
jp_gen.copy_to(sts[135], gj); sj.refresh_base()
gj.step_game(GamePad(0, -128, -128))
gj.step_game(GamePad(0x4000, -128, -128))
for r in range(138, 178):
    a = sj.action
    if r == 148: pd = GamePad(0x8000, -128, -128)
    elif r in (153, 154, 155): pd = GamePad(0, 0, 0)
    elif a == 0x0c000232: pd = GamePad(0xC000, -128, -128)
    else: pd = GamePad(0, -128, -128)
    gj.step_game(pd)
    if r in (147, 148, 152, 153, 154, 155, 162, 163, 164, 172, 173, 174):
        print(f"  r={r:3d}: pos=({sj.pos[0]:6.1f},{sj.pos[1]:7.1f},{sj.pos[2]:6.1f}) fv={sj.fvel:5.2f} yaw={sj.yaw:6d} a=0x{sj.action:x}")
