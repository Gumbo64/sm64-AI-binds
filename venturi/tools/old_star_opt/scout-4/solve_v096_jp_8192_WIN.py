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
    if 128 <= r <= 136: sts[r] = jp_gen.copy(gj)

# Test starting s=(-128,-128) (yaw=-8192!) at r_start in 130..136, then Dive -> Rollout -> land at (357,-1116,3929) -> Jump-Kick -> ACT_JUMP_LAND with fv >= 50.5!
us_dj_seq = [pus[116446 + r] for r in range(165, 218)]

for r_s in range(129, 137):
    for d_dive in range(0, 6):
        jp_gen.copy_to(sts[r_s], gj); sj.refresh_base()
        # Walk d_dive frames with (-128,-128) -> Dive (0x4000) -> Rollout (0x8000) -> land -> JK (0xC000) -> land!
        phase = 0; prev_a = 0; seq = []; done_jk = False; ready = None
        for k in range(45):
            a = sj.action
            if k < d_dive:
                b = 0x0000
            elif k == d_dive:
                b = 0x4000
            elif a == 0x00880456:  # ACT_DIVE_SLIDE -> Rollout!
                b = 0x8000 if prev_a == 0 else 0
            elif a == 0x0c000232:  # ACT_FORWARD_ROLLOUT_LAND -> Jump-Kick!
                b = 0xC000 if prev_a == 0 else 0
                done_jk = True
            elif a == 0x04000471 and done_jk:
                ready = (r_s + k, sj.pos, sj.fvel, sj.yaw, seq)
                break
            else:
                b = 0x0000
            prev_a = b & 0x8000
            pd = GamePad(b, -128, -128)
            seq.append(pd)
            gj.step_game(pd)
        if ready and ready[2] > 49.0 and abs(ready[1][0] - 357.0) < 5.0 and abs(ready[1][2] - 3929.0) < 5.0:
            r_rd, pos_rd, fv_rd, yw_rd, seq_rd = ready
            print(f"*** READY @ r={r_rd} (r_s={r_s}, d_dive={d_dive}): pos=({pos_rd[0]:.1f},{pos_rd[1]:.1f},{pos_rd[2]:.1f}) fv={fv_rd:.2f} yaw={yw_rd} ***")
            # Immediately test turning on r_rd (+ 0..2 extra frames) -> DJ + us_dj_seq -> LAND ON (-1205, -1116, 4619)!!
            st_rd = jp_gen.copy(gj)
            for ex_t in (0, 1, 2):
                for tsx, tsy in ((-127, -60), (-127, -30), (-127, 0), (-127, 40), (-127, 80), (-127, 127)):
                    for k_kick in (29, 30, 31, 32, 33):
                        jp_gen.copy_to(st_rd, gj); sj.refresh_base()
                        for _ in range(ex_t):
                            gj.step_game(GamePad(0, tsx, tsy))
                        # Launch frame (hold A + turn stick!)
                        gj.step_game(GamePad(0x8000, tsx, tsy))
                        a_l = sj.action; fv_l = sj.fvel; yw_l = sj.yaw
                        for k2 in range(1, 52):
                            pd0 = us_dj_seq[min(k2, len(us_dj_seq) - 1)]
                            b2 = 0x8000 if k2 < k_kick else (0xC000 if k2 == k_kick else 0)
                            gj.step_game(GamePad(b2, pd0.stick_x, pd0.stick_y))
                            if k2 > 25 and -1120 <= sj.pos[1] <= -1110 and sj.pos[0] < -1050 and (sj.action & 0x800) == 0:
                                print(f"  >>> BOOOOOOOOM!! LANDED ON (-1205,-1116,4619)!! ex_t=+{ex_t}f turn=({tsx},{tsy}) k_kick={k_kick} launch=(a=0x{a_l:x},fv={fv_l:.2f},yaw={yw_l}) -> LAND @ r={r_rd+ex_t+1+k2} ({r_rd+ex_t+1+k2-211:+d}f!!) pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.1f} <<<")
                                sys.exit(0)
print("Done scan.")
