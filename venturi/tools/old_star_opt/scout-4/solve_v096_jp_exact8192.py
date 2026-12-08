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
for r in range(1, 147):
    gj.step_game(pus[116446 + r])
    if r == 135: st135 = jp_gen.copy(gj)
    if r == 146: st146 = jp_gen.copy(gj)

# 1) Exact yaw window around -8192 at r=146->147 on JP!
print("=== Exact JP wall-preservation yaw window around -8192 ===")
good_yaws = []
for yw in range(-8250, -8130):
    jp_gen.copy_to(st146, gj); sj.refresh_base()
    ctypes.c_int16.from_address(sj.base + jp_core.JP["gMarioStates"] + 0x2e).value = yw
    gj.step_game(pus[116446 + 147])
    if sj.fvel > 40.0: good_yaws.append(yw)
print(f"Preserved yaws ({len(good_yaws)}): min={min(good_yaws) if good_yaws else None}, max={max(good_yaws) if good_yaws else None}, sample={good_yaws[:5]}..{good_yaws[-5:]}")

# 2) Find REAL ZERO-RAM-EDIT stick (sx, sy) at r=136..137 (from st135!) that gives yaw in good_yaws (specifically -8192) on ACT_DIVE_SLIDE -> Rollout -> Jump-Kick -> r=164!
# Remember: at r=135, Mario is at (737.7, -1116.0, 3760.5) yaw=-9224 fv=34.6 act=ACT_WALKING!
# On r=136..137, Mario turns & dives! Let's scan sticks (sx, sy) on r=136..137 that land yaw in good_yaws at r=138 (Rollout)!
print("\n=== Scanning REAL ZERO-RAM-EDIT (sx, sy) at r=136..137 -> exact yaw=-8192 on JP! ===")
found_real = []
for sx in range(-128, 0, 2):
    for sy in range(-128, 0, 2):
        jp_gen.copy_to(st135, gj); sj.refresh_base()
        gj.step_game(GamePad(0, sx, sy))        # r=136
        gj.step_game(GamePad(0x4000, sx, sy))   # r=137 Dive!
        gj.step_game(GamePad(0xC000, sx, sy))   # r=138 Rollout!
        if sj.yaw in good_yaws and sj.action == 0x10008a6 and sj.fvel > 45.0:
            # Continue holding (sx, sy) through r=139..164 (with exact US button pattern for 139..164)!
            ok_164 = True
            for r in range(139, 165):
                b = pus[116446 + r].button
                gj.step_game(GamePad(b, sx, sy))
            if sj.fvel > 48.0 and sj.action == 0x04000471:
                found_real.append((sj.fvel, sx, sy, sj.yaw, sj.pos))
                if len(found_real) <= 10:
                    print(f"  *** REAL ZERO-RAM-EDIT HIT!! s=({sx},{sy}) -> r=164: fv={sj.fvel:.2f} yaw={sj.yaw} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) act=0x{sj.action:x} ***", flush=True)
print(f"Total REAL hits at r=164 with fv > 48: {len(found_real)}!")
if found_real:
    found_real.sort(reverse=True)
    fv_b, sx_b, sy_b, yw_b, pos_b = found_real[0]
    print(f"BEST REAL r=164: fv={fv_b:.2f} s=({sx_b},{sy_b}) yaw={yw_b} pos={pos_b}")
    # Now test turning on r=164 (or r=164+1f) -> Double Jump + us_dj_seq -> LAND ON (-1205, -1116, 4619)!!
    us_dj_seq = [pus[116446 + r] for r in range(165, 216)]
    jp_gen.copy_to(st135, gj); sj.refresh_base()
    gj.step_game(GamePad(0, sx_b, sy_b))
    gj.step_game(GamePad(0x4000, sx_b, sy_b))
    gj.step_game(GamePad(0xC000, sx_b, sy_b))
    for r in range(139, 164):
        gj.step_game(GamePad(pus[116446 + r].button, sx_b, sy_b))
    st163_real = jp_gen.copy(gj)
    print(f"\nTesting launch from REAL st163_real (fv={sj.fvel:.2f} at r=163, yaw={sj.yaw}):")
    for extra_turn in (0, 1, 2):
        for tsx, tsy in ((-127, -60), (-127, -40), (-127, -20), (-127, 0), (-127, 40), (-127, 80)):
            for k_kick in (29, 30, 31, 32, 33):
                jp_gen.copy_to(st163_real, gj); sj.refresh_base()
                # r=164 land + extra_turn frames turning toward -10788!
                for _ in range(1 + extra_turn):
                    gj.step_game(GamePad(0, tsx, tsy))
                fv_l = sj.fvel; yw_l = sj.yaw; a_l = sj.action
                for k in range(52):
                    pd0 = us_dj_seq[min(k, len(us_dj_seq) - 1)]
                    b = 0x8000 if k < k_kick else (0xC000 if k == k_kick else 0)
                    gj.step_game(GamePad(b, pd0.stick_x, pd0.stick_y))
                    if k > 25 and -1120 <= sj.pos[1] <= -1110 and sj.pos[0] < -1050 and (sj.action & 0x800) == 0:
                        print(f"  *** BOOOOOOOOM!! REAL JP LANDING!! extra_turn=+{extra_turn}f turn=({tsx},{tsy}) k_kick={k_kick} launch=(fv={fv_l:.2f},yaw={yw_l},a=0x{a_l:x}) -> LANDED @ r={165+extra_turn+k} ({165+extra_turn+k-211:+d}f!!) pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.1f} ***")
                        sys.exit(0)
