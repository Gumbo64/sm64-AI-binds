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
for r in range(1, 130): gj.step_game(pus[116446 + r])
st129 = jp_gen.copy(gj)

# Find which stick on r=130..134 puts Mario into ACT_FREEFALL (0x100088c) at the crack WITH yaw == -8192!
for s_pre in [(-127, 0), (-127, 40), (-127, -40), (-127, -80), (-127, -100), (-100, -127), (-80, -127)]:
    for n_pre in (1, 2, 3, 4):
        jp_gen.copy_to(st129, gj); sj.refresh_base()
        hit_ff = None
        for r in range(130, 142):
            pd = GamePad(0, s_pre[0], s_pre[1]) if r < 130 + n_pre else GamePad(0, -128, -128)
            gj.step_game(pd)
            if sj.action == 0x0100088c and sj.yaw == -8192:
                hit_ff = (r, sj.pos, sj.fvel, sj.yaw)
                break
        if hit_ff:
            r_ff = hit_ff[0]
            # Now press B on r_ff+1 (ACT_DIVE_SLIDE!), A on r_ff+2 (ACT_FORWARD_ROLLOUT!), then follow to r=172!
            gj.step_game(GamePad(0x4000, -128, -128))  # r_ff+1 Dive -> ACT_DIVE_SLIDE!
            a1 = sj.action; p1 = sj.pos; fv1 = sj.fvel
            gj.step_game(GamePad(0x8000, -128, -128))  # r_ff+2 Rollout!
            a2 = sj.action
            want_jk = False; done_jk = False; ready = None
            for k in range(3, 40):
                a = sj.action
                if want_jk: b = 0xC000; want_jk = False; done_jk = True
                elif a == 0x0c000232: b = 0x8000; want_jk = True
                elif a == 0x04000471 and done_jk:
                    ready = (r_ff + k - 1, sj.pos, sj.fvel, sj.yaw); break
                else: b = 0
                gj.step_game(GamePad(b, -128, -128))
            print(f"HIT FF @ r={r_ff} (pre={s_pre} n={n_pre}): pos=({hit_ff[1][0]:.1f},{hit_ff[1][2]:.1f}) -> a1=0x{a1:x} fv1={fv1:.1f} a2=0x{a2:x} -> READY={ready}")
