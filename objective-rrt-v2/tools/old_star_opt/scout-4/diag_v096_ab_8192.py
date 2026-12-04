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
for r in range(1, 136):
    gj.step_game(pus[116446 + r])
    if r == 131: st131 = jp_gen.copy(gj)
    if r == 134: st134 = jp_gen.copy(gj)

# Method A: Check why r=136 hit crack in US -> trace s=(-128,-128) at r=134..136 with tiny tweak at r=132..133!
cnt_ff = 0; cnt_ds = 0
for sx in range(-128, 128, 16):
    for sy in range(-128, 128, 16):
        jp_gen.copy_to(st131, gj); sj.refresh_base()
        gj.step_game(GamePad(0, sx, sy))
        gj.step_game(GamePad(0, sx, sy))
        gj.step_game(GamePad(0, -128, -128))
        gj.step_game(GamePad(0, -128, -128))
        for r in range(136, 140):
            gj.step_game(GamePad(0, -128, -128))
            if sj.action == 0x0100088c and sj.yaw == -8192:
                cnt_ff += 1
                p_ff = sj.pos
                gj.step_game(GamePad(0x4000, -128, -128))
                if sj.action == 0x00880456:
                    cnt_ds += 1
                    print(f"  DS HIT!! s132=({sx},{sy}) FF@r={r}({p_ff[0]:.1f},{p_ff[2]:.1f}) -> DS@({sj.pos[0]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.2f}")
                    # Trace rollout -> JK!
                    gj.step_game(GamePad(0x8000, -128, -128))
                    for k in range(2, 32):
                        a = sj.action
                        b = 0x8000 if a == 0x0c000232 else (0xC000 if a == 0x03000880 else 0)
                        gj.step_game(GamePad(b, -128, -128))
                        if k in (2, 10, 15, 16, 17, 18, 25, 26, 27, 28):
                            print(f"    +{k:2d}: pos=({sj.pos[0]:6.1f},{sj.pos[1]:7.1f},{sj.pos[2]:6.1f}) fv={sj.fvel:5.2f} yaw={sj.yaw} a=0x{sj.action:x}")
                    break
                break
print(f"Method A summary: cnt_ff={cnt_ff}, cnt_ds={cnt_ds}")

# Method B: Pure Jump-Kick (peak y = -1056 << -993, NEVER clips over wall!) from r=135 -> land at (357,-1116,3929) -> Repeat Jump-Kick!
# WAIT A SECOND!! From r=147 T1 (ACT_DIVE_SLIDE at (357,-1116,3929), fv=49.65, yaw=-8192):
# What if on r=148 we press 0x0000 (wait? No, ACT_DIVE_SLIDE stops if you slide) -> what if we press A+B on r=148?!
# Wait: earlier we saw T1 r=147 had ACT_DIVE_SLIDE at (357,-1116,3929), fv=49.65, yaw=-8192!
# What does 0xC000 (A+B) or 0x4000 (B) do on ACT_DIVE_SLIDE, AND what does 1-frame Jump + Air-Dive at r=135 do?!
print("\nMethod B: Test 1-frame Jump -> Air-Dive -> ACT_DIVE_SLIDE at x~650 -> Rollout -> JK:")
jp_gen.copy_to(st134, gj); sj.refresh_base()
gj.step_game(GamePad(0, -128, -128))       # 135: yaw=-8192
gj.step_game(GamePad(0x8000, -128, -128))  # 136: Jump!
gj.step_game(GamePad(0x4000, -128, -128))  # 137: Air Dive!
for r in range(138, 178):
    a = sj.action
    if a == 0x00880456: b = 0x8000
    elif a == 0x0c000232: b = 0x8000
    elif a == 0x03000880: b = 0xC000
    else: b = 0
    gj.step_game(GamePad(b, -128, -128))
    if r in (138, 145, 148, 150, 152, 155, 160, 165, 170, 175) or a != sj.action:
        print(f"  r={r:3d} b={b:#06x}: pos=({sj.pos[0]:6.1f},{sj.pos[1]:7.1f},{sj.pos[2]:6.1f}) fv={sj.fvel:5.2f} yaw={sj.yaw} a=0x{sj.action:x}")
