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
for r in range(1, 137):
    gj.step_game(pus[116446 + r])
    if r == 135: st135 = jp_gen.copy(gj)
    if r == 136: st136_us = jp_gen.copy(gj)

# Test 1: From st135: r=136 walk (-128,-128) -> r=137 Dive (-128,-128) -> land r=147 (ACT_DIVE_SLIDE, fv=49.65, yaw=-8192!)
#   -> r=148 Rollout (A, -128,-128) -> land r=162 (ACT_FORWARD_ROLLOUT_LAND, fv=51.9!)
#   -> r=163 Jump-Kick (A+B, -128,-128) -> land r=173 (ACT_JUMP_LAND, fv=52.5+!)
# Test 2: From st136_us (already in ACT_FREEFALL 0x100088c at y=-1116!): r=137 Dive (-128,-128) -> r=138 Rollout -> r=153 JK -> r=164 DJ (-1f vs US!!)!
for name, st_in, pre_seq in [
    ("T1 (r136 walk -> Dive -> Rollout -> JK)", st135, [GamePad(0, -128, -128), GamePad(0x4000, -128, -128)]),
    ("T2 (st136_us -> r137 Dive -> Rollout -> JK)", st136_us, [GamePad(0x4000, -128, -128)]),
]:
    print(f"\n=== {name} ===")
    jp_gen.copy_to(st_in, gj); sj.refresh_base()
    for pd in pre_seq: gj.step_game(pd)
    r_cur = 137
    print(f"  r={r_cur}: pos=({sj.pos[0]:6.1f},{sj.pos[1]:7.1f},{sj.pos[2]:6.1f}) fv={sj.fvel:5.2f} yaw={sj.yaw} a=0x{sj.action:x}")
    # Auto-chain: ACT_DIVE_SLIDE -> A (Rollout) -> ACT_FORWARD_ROLLOUT_LAND -> A+B (JK) -> ACT_JUMP_LAND!
    done_jk = False; prev_a = 0
    for step_k in range(40):
        r_cur += 1
        a = sj.action
        if a == 0x00880456:  # ACT_DIVE_SLIDE -> press A for rollout!
            b = 0x8000 if prev_a == 0 else 0
        elif a == 0x0c000232:  # ACT_FORWARD_ROLLOUT_LAND -> press A+B for Jump-Kick!
            b = 0xC000 if prev_a == 0 else 0
            done_jk = True
        elif a == 0x04000471 and done_jk:  # ACT_JUMP_LAND after JK!
            print(f"  *** READY TO DOUBLE JUMP @ r={r_cur-1}: pos=({sj.pos[0]:6.1f},{sj.pos[1]:7.1f},{sj.pos[2]:6.1f}) fv={sj.fvel:5.2f} yaw={sj.yaw} a=0x{a:x} ***")
            break
        elif a in (0x010008a6, 0x018008ac):
            b = 0x0000  # release A/B in air so rising edge triggers immediately on land!
        else:
            b = 0x0000
        prev_a = b & 0x8000
        gj.step_game(GamePad(b, -128, -128))
        if r_cur in (138, 146, 147, 148, 152, 153, 154, 162, 163, 164, 172, 173, 174):
            print(f"  r={r_cur:3d}: pos=({sj.pos[0]:6.1f},{sj.pos[1]:7.1f},{sj.pos[2]:6.1f}) fv={sj.fvel:5.2f} yaw={sj.yaw} a=0x{sj.action:x}")
