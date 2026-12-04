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

# Scan steering r=130..133 slightly south (more -X, less +Z -> sx=-127, sy in [-60..+40]) then turning to exact yaw=-8192 ((-128,-128)) on r=134..135,
# so Mario hits the 1-frame ACT_FREEFALL (0x100088c) step at r=136 WITH yaw == -8192!!
# Then r=137 Dive -> ACT_DIVE_SLIDE -> r=138 Rollout -> r=153 land at (357,-1116,3929) -> r=154 JK -> r=164 ACT_JUMP_LAND with fv >= 51.0!!
us_dj_seq = [pus[116446 + r] for r in range(165, 218)]

found = []
for sy_s in range(-120, 60, 10):
    for n_s in (1, 2, 3, 4):
        for r_dive in range(134, 141):
            jp_gen.copy_to(st129, gj); sj.refresh_base()
            seq = []; want_jk = False; done_jk = False; prev_a = 0; ready = None
            for r in range(130, 175):
                a = sj.action
                if r < 130 + n_s:
                    pd = GamePad(0, -127, sy_s)
                elif r < r_dive:
                    pd = GamePad(0, -128, -128)
                elif r == r_dive:
                    pd = GamePad(0x4000, -128, -128)
                elif want_jk:
                    pd = GamePad(0xC000, -128, -128); want_jk = False; done_jk = True
                elif a == 0x00880456:
                    pd = GamePad(0x8000 if prev_a == 0 else 0, -128, -128)
                elif a == 0x0c000232:
                    pd = GamePad(0x8000, -128, -128); want_jk = True
                elif a == 0x04000471 and done_jk:
                    ready = (r - 1, sj.pos, sj.fvel, sj.yaw, seq)
                    break
                else:
                    pd = GamePad(0, -128, -128)
                prev_a = pd.button & 0x8000
                seq.append(pd)
                gj.step_game(pd)
            if ready and ready[2] > 49.0 and abs(ready[1][0] - 357.0) < 5.0 and abs(ready[1][2] - 3929.0) < 5.0:
                found.append((ready[0], -ready[2], sy_s, n_s, r_dive, ready))

found.sort()
print(f"*** FOUND {len(found)} EXACT JP -8192 CORNER-STORAGE LAUNCHES AT (357,-1116,3929)!! ***")
for r_rd, neg_fv, sy_s, n_s, r_dive, ready in found[:10]:
    print(f"  r={r_rd:3d} (US 164 -> {r_rd-164:+d}f!!) fv={-neg_fv:.2f} yaw={ready[3]} (sy_s={sy_s}, n_s={n_s}, r_dive={r_dive}) pos=({ready[1][0]:.1f},{ready[1][1]:.1f},{ready[1][2]:.1f})")

# Immediately test launching from top 5 -> turning on r_rd (+0..2f) -> DJ + air-brake + Jump-Kick -> LAND ON (-1205,-1116,4619)!!
for r_rd, neg_fv, sy_s, n_s, r_dive, ready in found[:5]:
    jp_gen.copy_to(st129, gj); sj.refresh_base()
    for pd in ready[4]: gj.step_game(pd)
    st_rd = jp_gen.copy(gj)
    best_l = (1e9, None)
    for ex_t in (0, 1, 2):
        for tsx, tsy in ((-127, -78), (-127, -60), (-127, -40), (-127, -20), (-127, 0), (-127, 40), (-127, 80), (-127, 127)):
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
                    if k2 > 25:
                        d = math.dist(sj.pos, (-1205.1, -1116.0, 4619.0))
                        if d < best_l[0]: best_l = (d, (ex_t, (tsx,tsy), k_kick, hex(a_l), round(fv_l,1), yw_l, r_rd+ex_t+1+k2, tuple(round(v,1) for v in sj.pos)))
                        if -1120 <= sj.pos[1] <= -1110 and sj.pos[0] < -1050 and (sj.action & 0x800) == 0:
                            print(f"\n>>> BOOOOOOOOOOOOOOOM!! REAL 100% JP GAP LANDING!! r_rd={r_rd} ex_t=+{ex_t}f turn=({tsx},{tsy}) k_kick={k_kick} <<<")
                            print(f">>> launch=(a=0x{a_l:x}, fv={fv_l:.2f}, yaw={yw_l}) -> LAND @ r={r_rd+ex_t+1+k2} (US 211 -> {r_rd+ex_t+1+k2-211:+d}f!!) pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.1f} <<<")
                            sys.exit(0)
    print(f"  (r_rd={r_rd} closest approach: d={best_l[0]:.1f} {best_l[1]})")
