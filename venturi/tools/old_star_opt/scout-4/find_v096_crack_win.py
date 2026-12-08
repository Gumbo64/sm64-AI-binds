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
for r in range(1, 132): gj.step_game(pus[116446 + r])
st131 = jp_gen.copy(gj)

# Scan small tweaks to r=132..134 (then (-128,-128) on r=135..136) to hit ACT_FREEFALL (0x100088c) WITH yaw == -8192!
us_dj_seq = [pus[116446 + r] for r in range(165, 218)]
for sx in range(-128, 128, 16):
    for sy in range(-128, 128, 16):
        jp_gen.copy_to(st131, gj); sj.refresh_base()
        gj.step_game(GamePad(0, sx, sy))         # 132
        gj.step_game(GamePad(0, sx, sy))         # 133
        gj.step_game(GamePad(0, -128, -128))     # 134
        gj.step_game(GamePad(0, -128, -128))     # 135 -> yaw=-8192!
        # Check r=136..139 for ACT_FREEFALL (0x100088c) with yaw == -8192!
        hit_ff = None
        for r in range(136, 140):
            gj.step_game(GamePad(0, -128, -128))
            if sj.action == 0x0100088c and sj.yaw == -8192:
                hit_ff = (r, sj.pos, sj.fvel); break
        if hit_ff:
            r_ff = hit_ff[0]
            gj.step_game(GamePad(0x4000, -128, -128))  # r_ff+1 -> ACT_DIVE_SLIDE!
            if sj.action != 0x00880456: continue
            a1 = sj.action; p1 = sj.pos; fv1 = sj.fvel
            gj.step_game(GamePad(0x8000, -128, -128))  # r_ff+2 -> ACT_FORWARD_ROLLOUT!
            want_jk = False; done_jk = False; ready = None
            for k in range(3, 35):
                a = sj.action
                if want_jk: b = 0xC000; want_jk = False; done_jk = True
                elif a == 0x0c000232: b = 0x8000; want_jk = True
                elif a == 0x04000471 and done_jk:
                    ready = (r_ff + k - 1, sj.pos, sj.fvel, sj.yaw); break
                else: b = 0
                gj.step_game(GamePad(b, -128, -128))
            if ready:
                print(f"*** JACKPOT!! s132=({sx:4d},{sy:4d}) FF@r={r_ff} DS@({p1[0]:.1f},{p1[2]:.1f}) -> READY @ r={ready[0]} ({ready[0]-164:+d}f!!) pos=({ready[1][0]:.1f},{ready[1][1]:.1f},{ready[1][2]:.1f}) fv={ready[2]:.2f} yaw={ready[3]} ***")
                # Immediately test Double Jump -> LAND ON (-1205,-1116,4619)!!
                st_rd = jp_gen.copy(gj)
                for ex_t in (0, 1, 2):
                    for tsx, tsy in ((-127, -75), (-127, -50), (-127, -20), (-127, 0), (-127, 40), (-127, 80), (-127, 127)):
                        for k_kick in (29, 30, 31, 32, 33):
                            jp_gen.copy_to(st_rd, gj); sj.refresh_base()
                            for _ in range(ex_t): gj.step_game(GamePad(0, tsx, tsy))
                            gj.step_game(GamePad(0x8000, tsx, tsy))
                            a_l = sj.action; fv_l = sj.fvel; yw_l = sj.yaw
                            for k2 in range(1, 52):
                                pd0 = us_dj_seq[min(k2, len(us_dj_seq) - 1)]
                                b2 = 0x8000 if k2 < k_kick else (0xC000 if k2 == k_kick else 0)
                                gj.step_game(GamePad(b2, pd0.stick_x, pd0.stick_y))
                                if k2 > 25 and -1120 <= sj.pos[1] <= -1110 and sj.pos[0] < -1050 and (sj.action & 0x800) == 0:
                                    print(f"  >>> BOOOOOOOOOOOOOOOM!! REAL 100% JP GAP LANDING!! ex_t=+{ex_t}f turn=({tsx},{tsy}) k_kick={k_kick} launch=(a=0x{a_l:x},fv={fv_l:.2f},yaw={yw_l}) -> LAND @ r={ready[0]+ex_t+1+k2} (US 211 -> {ready[0]+ex_t+1+k2-211:+d}f!!) pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.1f} <<<")
                                    sys.exit(0)
print("Done.")
