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
    if 120 <= r <= 135: sts[r] = jp_gen.copy(gj)

# Scan switching to (-128,-128) (exact yaw=-8192!) at r_turn in 122..135, then Dive at r_dive in r_turn..r_turn+12!
# Auto-chain: ACT_DIVE_SLIDE -> A (Rollout) -> ACT_FORWARD_ROLLOUT_LAND -> A+B (Jump-Kick) -> ACT_JUMP_LAND @ (357,-1116,3929)!
us_dj_seq = [pus[116446 + r] for r in range(165, 218)]
ready_list = []
for r_turn in range(122, 136):
    for d_dive in range(0, 12):
        jp_gen.copy_to(sts[r_turn], gj); sj.refresh_base()
        prev_a = 0; done_jk = False; seq = []; ready = None; want_jk = False
        for k in range(55):
            a = sj.action
            if k < d_dive:
                b = 0x0000
            elif k == d_dive:
                b = 0x4000
            elif want_jk:
                b = 0xC000; want_jk = False; done_jk = True
            elif a == 0x00880456:  # ACT_DIVE_SLIDE -> Rollout!
                b = 0x8000 if prev_a == 0 else 0
            elif a == 0x0c000232:  # ACT_FORWARD_ROLLOUT_LAND -> A on this frame, then A+B on NEXT frame for Jump-Kick!
                b = 0x8000; want_jk = True
            elif a == 0x04000471 and done_jk:
                ready = (r_turn + k, sj.pos, sj.fvel, sj.yaw, seq)
                break
            else:
                b = 0x0000
            prev_a = b & 0x8000
            pd = GamePad(b, -128, -128)
            seq.append(pd)
            gj.step_game(pd)
        if ready and ready[2] > 40.0:
            d_c = math.dist(ready[1], (357.0, -1116.0, 3929.0))
            ready_list.append((d_c, ready[0], -ready[2], r_turn, d_dive, ready))

ready_list.sort()
print(f"FOUND {len(ready_list)} ACT_JUMP_LAND states! Top 12 closest to (357,-1116,3929):")
for d_c, r_rd, neg_fv, r_turn, d_dive, ready in ready_list[:12]:
    print(f"  d_corner={d_c:6.1f} r={r_rd:3d} ({r_rd-164:+d}f) fv={-neg_fv:.2f} yaw={ready[3]} (r_turn={r_turn}, d_dive={d_dive}) pos=({ready[1][0]:.1f},{ready[1][1]:.1f},{ready[1][2]:.1f})")

for d_c, r_rd, neg_fv, r_turn, d_dive, ready in ready_list[:5]:
    jp_gen.copy_to(sts[r_turn], gj); sj.refresh_base()
    for pd in ready[4]: gj.step_game(pd)
    st_rd = jp_gen.copy(gj)
    # Remember: in ACT_JUMP_LAND (0x4000471), Mario can turn 0x800 (2048) per frame!
    # US yaw=-10788 is -2596 from -8192 -> 1 frame turns to -10240 (or 2 frames to -10788)!
    for ex_t in (0, 1, 2):
        for tsx, tsy in ((-127, -75), (-127, -60), (-127, -40), (-127, -20), (-127, 0), (-127, 40), (-127, 80), (-127, 127)):
            for k_kick in (29, 30, 31, 32, 33):
                jp_gen.copy_to(st_rd, gj); sj.refresh_base()
                for _ in range(ex_t):
                    gj.step_game(GamePad(0, tsx, tsy))
                gj.step_game(GamePad(0x8000, tsx, tsy))
                a_l = sj.action; fv_l = sj.fvel; yw_l = sj.yaw
                for k2 in range(1, 52):
                    pd0 = us_dj_seq[min(k2, len(us_dj_seq) - 1)]
                    b2 = 0x8000 if k2 < k_kick else (0xC000 if k2 == k_kick else 0)
                    gj.step_game(GamePad(b2, pd0.stick_x, pd0.stick_y))
                    if k2 > 25 and -1120 <= sj.pos[1] <= -1110 and sj.pos[0] < -1050 and (sj.action & 0x800) == 0:
                        print(f"\n*** BOOOOOOOOOOOOOOOM!! REAL JP GAP LANDING!! r_turn={r_turn} d_dive={d_dive} r_rd={r_rd} ex_t=+{ex_t}f turn=({tsx},{tsy}) k_kick={k_kick} ***")
                        print(f"*** launch=(a=0x{a_l:x}, fv={fv_l:.2f}, yaw={yw_l}) -> LAND @ r={r_rd+ex_t+1+k2} (US 211 -> {r_rd+ex_t+1+k2-211:+d}f!!) pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.1f} ***")
                        sys.exit(0)
