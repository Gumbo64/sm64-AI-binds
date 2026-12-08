import os, sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)

# 1) Check how v096_opt.m64 crossed!
for i in range(143102): gj.step_game(p96_opt[i])
st0 = jp_gen.copy(gj)
print("v096_opt.m64 (723f) key frames:")
for i in range(143102, len(p96_opt)):
    gj.step_game(p96_opt[i])
    r = i - 143101
    if r % 40 == 0 or (sj.stars >= 92 and r < 620):
        print(f"  opt r={r:3d}: pos=({sj.pos[0]:7.1f},{sj.pos[1]:7.1f},{sj.pos[2]:7.1f}) fv={sj.fvel:5.1f} a=0x{sj.action:x} st={sj.stars}")
        if sj.stars >= 92: break

# 2) Check why US r=147 hit wall at (357, 3929): print floor_y & wall at r=130..165 on US vs JP!
jp_gen.copy_to(st0, gj); sj.refresh_base()
sts = {}
for r in range(1, 148):
    gj.step_game(pus[116446 + r])
    if 118 <= r <= 146: sts[r] = jp_gen.copy(gj)
    if 135 <= r <= 147:
        fy = ctypes.c_float.from_address(sj.base + jp_core.JP["gMarioStates"] + 0x70).value
        wptr = ctypes.c_uint32.from_address(sj.base + jp_core.JP["gMarioStates"] + 0x60).value
        print(f"  JP r={r:3d}: pos=({sj.pos[0]:6.1f},{sj.pos[1]:7.1f},{sj.pos[2]:6.1f}) fy={fy:7.1f} wall=0x{wptr:x} fv={sj.fvel:5.1f} a=0x{sj.action:x}")

# 3) Test: starting from r_s in 120..138, steer toward (-1205, 4619) at y=-1116:
#    Check EVERY dive-rollout (B -> A) + immediate Jump-Kick / Double-Jump at landing (keeping clear of wall so fv >= 46!)
print("\nTesting JP clean high-speed jumps (DR -> DJ + Kick, and DR -> JK -> DJ + Kick, and LJ) across the gap:")
best_gap = (1e9, None)
for r_s in range(122, 138):
    for sx, sy in ((-127, -78), (-127, -65), (-127, -50), (-127, -95), (-115, -110), (-127, -115)):
        # Sequence: run w=0..4f, Dive (B), Rollout (A), wait till land on y=-1116, IMMEDIATELY press A (Double Jump if from rollout? Wait: rollout -> 0x0c000232 = ACT_FORWARD_ROLLOUT_LAND! Can you double jump from ACT_FORWARD_ROLLOUT_LAND? Let's check what action A produces!)
        for w in range(0, 6):
            for do_jk in (False, True):
                jp_gen.copy_to(sts[r_s], gj); sj.refresh_base()
                st_ph = 0; jk_done = False; dj_k = None
                for k in range(105):
                    if k < w: pd = GamePad(0, sx, sy)
                    elif k == w: pd = GamePad(0x4000, sx, sy)
                    elif k == w + 1: pd = GamePad(0x8000, sx, sy)
                    elif st_ph == 0:
                        pd = GamePad(0, sx, sy)
                        if k >= w + 8 and -1120 <= sj.pos[1] <= -1110 and (sj.action & 0x800) == 0:
                            if do_jk and not jk_done:
                                st_ph = 1; jk_k = k; jk_done = True
                            else:
                                st_ph = 2; dj_k = k
                    elif st_ph == 1:
                        # Jump-kick hop (1f A+B -> lands in ACT_JUMP_LAND -> next A is DOUBLE JUMP!)
                        if k == jk_k: pd = GamePad(0x8000, sx, sy)
                        elif k == jk_k + 1: pd = GamePad(0xC000, sx, sy)
                        else: pd = GamePad(0, sx, sy)
                        if k >= jk_k + 6 and -1120 <= sj.pos[1] <= -1110 and (sj.action & 0x800) == 0:
                            st_ph = 2; dj_k = k
                    elif st_ph == 2:
                        if k < dj_k + 30: pd = GamePad(0x8000, -126, -67)
                        elif k == dj_k + 30: pd = GamePad(0xC000, -126, -67)
                        else: pd = GamePad(0, -126, -67)
                    gj.step_game(pd)
                    if st_ph == 2 and k == dj_k + 1:
                        launch_info = (r_s + k, sj.pos, sj.fvel, sj.action)
                    if st_ph == 2 and k > dj_k + 15:
                        d = math.dist(sj.pos, (-1205.1, -1116.0, 4619.0))
                        if d < best_gap[0]:
                            best_gap = (d, (r_s, w, do_jk, sx, sy, launch_info, r_s + k, sj.pos, sj.fvel, sj.action))
                        if -1120 <= sj.pos[1] <= -1110 and sj.pos[0] < -1000 and (sj.action & 0x800) == 0:
                            print(f"  *** LANDED ON TARGET!! r={r_s+k} ({r_s+k-211:+d}f) r_s={r_s} w={w} jk={do_jk} ({sx},{sy}) launch={launch_info} land=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.1f} ***")
                            break
print(f"\nBest gap approach: d={best_gap[0]:.1f} info={best_gap[1]}")
