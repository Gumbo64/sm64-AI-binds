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
for r in range(1, 134): gj.step_game(pus[116446 + r])
st133 = jp_gen.copy(gj)

# Test Long Jump from r=134..136 (when Mario is in ACT_WALKING with fv=34..36, yaw ~ -9654..-10788)!
# Note: in ACT_WALKING, pressing Z enters ACT_CROUCH_SLIDE (0x00880455), then next frame Z+A enters ACT_LONG_JUMP (0x03000888)!
# Wait: you can also press Z+A on the SAME frame in ACT_WALKING to do ACT_LONG_JUMP directly? Let's test both!
print("=== Testing ACT_LONG_JUMP -> ACT_JUMP -> ACT_JUMP_LAND -> ACT_DOUBLE_JUMP on LIVE JP (ZERO RAM EDITS!) ===")
us_dj = [pus[116446 + r] for r in range(165, 218)]

# First inspect r=133..137 states and test Z / Z+A -> ACT_LONG_JUMP!
for r_lj in (134, 135, 136):
    for same_frame in (True, False):
        for h_lj in (1, 2, 3, 4, 5, 6, 8, 10, 12):
            jp_gen.copy_to(st133, gj); sj.refresh_base()
            # Step up to r_lj using US inputs
            for r in range(134, r_lj):
                gj.step_game(pus[116446 + r])
            # Initiate LJ with US-like yaw (-10788 -> stick (-127, -78))
            if same_frame:
                gj.step_game(GamePad(0xa000, -127, -78)) # Z+A
                r_cur = r_lj
            else:
                gj.step_game(GamePad(0x2000, -127, -78)) # Z -> ACT_CROUCH_SLIDE
                gj.step_game(GamePad(0xa000, -127, -78)) # Z+A -> ACT_LONG_JUMP
                r_cur = r_lj + 1
            if sj.action != 0x03000888:
                continue
            # Hold A for h_lj frames total (already held 1), then release A!
            landed_lj = False
            for k in range(1, 25):
                btn = 0x8000 if k < h_lj else 0x0000
                gj.step_game(GamePad(btn, -127, -78))
                r_cur += 1
                if sj.action == 0x00000479: # ACT_LONG_JUMP_LAND!
                    landed_lj = True
                    break
                if sj.pos[1] < -1150:
                    break
            if landed_lj and abs(sj.pos[0] - 357.0) < 2.0 and abs(sj.pos[2] - 3929.0) < 2.0:
                print(f"  LJ LANDED PINNED!! r_lj={r_lj} same={same_frame} h_lj={h_lj:2d} -> r={r_cur} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.2f} yaw={sj.yaw} act={sj.action:x}")
                st_ljl = jp_gen.copy(gj)
                # Now from ACT_LONG_JUMP_LAND: try 1 short-hop ACT_JUMP (hold A for h_j frames) -> ACT_JUMP_LAND!
                for h_j in (1, 2):
                    jp_gen.copy_to(st_ljl, gj); sj.refresh_base()
                    r2 = r_cur
                    # Press A (no Z!) on next frame -> ACT_JUMP!
                    gj.step_game(GamePad(0x8000, -127, -78))
                    r2 += 1
                    a_j = sj.action
                    if a_j != 0x03000880:
                        continue
                    for k2 in range(1, 25):
                        btn = 0x8000 if k2 < h_j else 0x0000
                        gj.step_game(GamePad(btn, -127, -78))
                        r2 += 1
                        if sj.action == 0x04000471: # ACT_JUMP_LAND!
                            if abs(sj.pos[0] - 357.0) < 2.0 and abs(sj.pos[2] - 3929.0) < 2.0:
                                print(f"    -> ACT_JUMP LANDED PINNED!! h_j={h_j} r={r2} (vs US 164: {r2-164:+d}f!) fv={sj.fvel:.2f} yaw={sj.yaw} act={sj.action:x}")
                                # Immediately test ACT_DOUBLE_JUMP across the 1708u gap!!
                                st_jl = jp_gen.copy(gj)
                                for dk in (-2, -1, 0, 1, 2):
                                    jp_gen.copy_to(st_jl, gj); sj.refresh_base()
                                    k_kick = 31 + dk
                                    for kd in range(len(us_dj)):
                                        if kd < k_kick:
                                            src = us_dj[min(kd, 30)]
                                            gj.step_game(GamePad(src.button & ~0x4000, src.stick_x, src.stick_y))
                                        elif kd == k_kick:
                                            gj.step_game(GamePad(0xc000, us_dj[31].stick_x, us_dj[31].stick_y))
                                        else:
                                            src = us_dj[min(kd - dk, len(us_dj) - 1)]
                                            gj.step_game(src)
                                        if sj.pos[1] <= -1115.5 and kd > 25:
                                            if abs(sj.pos[1] - (-1116.0)) < 0.6 and sj.pos[0] < -1180.0 and sj.pos[2] >= 4590.0:
                                                print(f"      *** GAP CROSSED ON LIVE JP!! ZERO RAM EDITS!! r_land={r2+1+kd} (vs US 211: {r2+1+kd-211:+d}f!) pos=({sj.pos[0]:.1f},-1116.0,{sj.pos[2]:.1f}) fv={sj.fvel:.2f} dk={dk:+d} ***")
                                            break
                            break
                        if sj.pos[1] < -1150:
                            break
