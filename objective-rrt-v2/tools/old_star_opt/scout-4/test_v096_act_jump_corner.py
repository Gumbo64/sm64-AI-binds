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
for r in range(1, 138): gj.step_game(pus[116446 + r])
st137 = jp_gen.copy(gj)
print(f"Real US st137 on JP: pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.2f} yaw={sj.yaw} act={sj.action:x}")

# 1) Test how ACT_JUMP (0x03000880) builds fv while pinned at (357,-1116,3929) @ yaw=-10788!
# First find the highest fv153 we can get at r=153 (ACT_FORWARD_ROLLOUT_LAND) WITHOUT hitting x=307 wall during r=138..153!
print("\n=== 1) Avoid x=307 during Rollout (r=138..153) @ yaw=-10788 to keep MAX fv153! ===")
best_r153 = []
for brake_stick in [(127, 78), (127, 0), (0, 127), (64, 110), (110, 64), (127, 127), (0, 0)]:
    for r_bs in range(138, 148):
        for r_be in range(r_bs, 153):
            jp_gen.copy_to(st137, gj); sj.refresh_base()
            hit_zero = False
            for r in range(138, 154):
                p = pus[116446 + r]
                if r_bs <= r <= r_be:
                    gj.step_game(GamePad(p.button, brake_stick[0], brake_stick[1]))
                else:
                    gj.step_game(GamePad(p.button, -127, -78))
                if sj.fvel < 5.0:
                    hit_zero = True
                    break
            if not hit_zero and sj.action == 0x0c000232 and sj.pos[0] >= 357.0:
                best_r153.append((sj.fvel, sj.pos[0], sj.pos[2], brake_stick, r_bs, r_be))

best_r153.sort(reverse=True)
print(f"Found {len(best_r153)} zero-wall-loss r=153 ACT_FORWARD_ROLLOUT_LAND states @ yaw=-10788!!")
for b in best_r153[:10]:
    print(f"  fv153={b[0]:.2f} pos=({b[1]:.1f},-1116,{b[2]:.1f}) | brake={b[3]} r={b[4]}..{b[5]}")

# 2) ALSO CHECK: What if Mario starts ACT_FORWARD_ROLLOUT further EAST (at x=800..920) by turning earlier at r=125..135?!
# Wait: FIRST test ACT_JUMP from the top r=153 state!
if best_r153:
    top = best_r153[0]
    jp_gen.copy_to(st137, gj); sj.refresh_base()
    for r in range(138, 154):
        p = pus[116446 + r]
        if top[4] <= r <= top[5]:
            gj.step_game(GamePad(p.button, top[3][0], top[3][1]))
        else:
            gj.step_game(GamePad(p.button, -127, -78))
    st153 = jp_gen.copy(gj)
    print(f"\n=== 2) Test ACT_JUMP (hold A for h frames, then release!) from top r=153 (fv={sj.fvel:.2f}, pos=({sj.pos[0]:.1f},{sj.pos[2]:.1f}), yaw={sj.yaw}) ===")
    for h in range(1, 15):
        jp_gen.copy_to(st153, gj); sj.refresh_base()
        # Need A=0 on r=153? Wait: pus[116446+153] had btn=0x8000! Let's check if r=154 0x8000 triggers ACT_JUMP!
        # Let's try releasing A on r=153 first? Or check directly from st153!
        gj.step_game(GamePad(0x0000, -127, -78)) # r=154: release A? Check action!
        a154 = sj.action
        jp_gen.copy_to(st153, gj); sj.refresh_base()
        # Try 0x8000 on r=154..154+h-1!
        for k in range(1, 30):
            btn = 0x8000 if k <= h else 0x0000
            gj.step_game(GamePad(btn, -127, -78))
            if k == 1: a1 = sj.action
            if sj.action == 0x04000471:
                print(f"  direct h={h:2d}: a1={a1:x} land@r={153+k} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.2f} yaw={sj.yaw}")
                break
            if sj.pos[1] < -1150:
                print(f"  direct h={h:2d}: a1={a1:x} FELL at r={153+k} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.2f}")
                break

    # Also test releasing A on r=153 (so r=154 has a clean A rising edge -> ACT_JUMP!)
    jp_gen.copy_to(st137, gj); sj.refresh_base()
    for r in range(138, 154):
        p = pus[116446 + r]
        btn = 0x0000 if r == 153 else p.button
        if top[4] <= r <= top[5]:
            gj.step_game(GamePad(btn, top[3][0], top[3][1]))
        else:
            gj.step_game(GamePad(btn, -127, -78))
    st153_noA = jp_gen.copy(gj)
    print(f"\n=== 2b) Same with A=0 on r=153 (clean A rising edge on r=154 -> ACT_JUMP!) ===")
    for h in range(1, 15):
        jp_gen.copy_to(st153_noA, gj); sj.refresh_base()
        max_y = -2000.0
        for k in range(1, 35):
            btn = 0x8000 if k <= h else 0x0000
            gj.step_game(GamePad(btn, -127, -78))
            if k == 1: a1 = sj.action
            if sj.pos[1] > max_y: max_y = sj.pos[1]
            if sj.action == 0x04000471:
                print(f"  clean h={h:2d}: a1={a1:x} max_y={max_y:6.1f} land@r={153+k} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.2f} yaw={sj.yaw}")
                break
            if sj.pos[1] < -1150:
                print(f"  clean h={h:2d}: a1={a1:x} max_y={max_y:6.1f} FELL at r={153+k} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.2f}")
                break
