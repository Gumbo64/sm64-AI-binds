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
for r in range(1, 136):
    gj.step_game(pus[116446 + r])
    if 122 <= r <= 135: sts[r] = jp_gen.copy(gj)

for r_turn, d_dive in [(126, 4), (128, 4), (130, 3), (132, 2)]:
    print(f"\n=== r_turn={r_turn} d_dive={d_dive} ===")
    jp_gen.copy_to(sts[r_turn], gj); sj.refresh_base()
    prev_a = 0; want_jk = False; done_jk = False
    for k in range(42):
        a = sj.action
        if k < d_dive: b = 0
        elif k == d_dive: b = 0x4000
        elif want_jk: b = 0xC000; want_jk = False; done_jk = True
        elif a == 0x00880456: b = 0x8000 if prev_a == 0 else 0
        elif a == 0x0c000232: b = 0x8000; want_jk = True
        else: b = 0
        prev_a = b & 0x8000
        gj.step_game(GamePad(b, -128, -128))
        if k <= d_dive + 1 or a != sj.action or (k % 5 == 0):
            print(f"  r={r_turn+k:3d} b={b:#06x}: pos=({sj.pos[0]:6.1f},{sj.pos[1]:7.1f},{sj.pos[2]:6.1f}) fv={sj.fvel:5.2f} yaw={sj.yaw:6d} a=0x{sj.action:x}")
