#!/usr/bin/env python3
"""Run LockstepSession on V027 from chain/v026.m64 (US 34685..37559) and diagnose every divergence."""
import math
import sys

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
from sm64_binds import SM64GameGenerator
import jp_core as C

jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
us_gen = SM64GameGenerator.from_file(C.US_ROM)

hdr, v026_pads = C.load_m64("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port/chain/v026.m64")
_, us_all = C.load_m64(C.US_M64)

g_jp = jp_gen.create_game()
for p in v026_pads:
    g_jp.step_game(p)

g_us = us_gen.create_game()
for i in range(34685):
    g_us.step_game(us_all[i])

jp_out = list(v026_pads)
sess = C.LockstepSession(g_us, 34685, g_jp, us_all, jp_pads_out=jp_out, prev_jp_btn=v026_pads[-1].button, jp_gen=jp_gen)

prev_cj, prev_cu = 0, 0
first_pos_diff = None
entered_bbh = False
while sess.u_idx < 37559:
    sess.step_once()
    su, sj = sess.su, sess.sj
    u = sess.u_idx
    d = math.dist(sj.pos, su.pos)
    if not entered_bbh and sj.level == 4 and sj.area == 1:
        entered_bbh = True
        print(f"[ENTER BBH] u={u} (v27_rel={u-35123}) j={len(sess.jp_pads)} (df={len(sess.jp_pads)-len(v026_pads)-(u-34685):+d}) d={d:.2f} JP_rng=0x{sj.rng:04x} US_rng=0x{su.rng:04x} JP_gt={sj.gt} US_gt={su.gt}")
    if sj.coins != prev_cj or su.coins != prev_cu:
        if sj.coins != su.coins and (sj.coins - prev_cj != su.coins - prev_cu):
            print(f"  [COIN DIFF] u={u} (rel={u-35123}) j={len(sess.jp_pads)} JP_c={sj.coins}({sj.coins-prev_cj:+d}) US_c={su.coins}({su.coins-prev_cu:+d}) d={d:.2f} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f})")
        prev_cj, prev_cu = sj.coins, su.coins
    if d > 0.5 and first_pos_diff is None and u >= 35123:
        first_pos_diff = u
        print(f"  [FIRST POS DIFF] u={u} (rel={u-35123}) j={len(sess.jp_pads)} d={d:.2f} JP=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f},0x{sj.action:08x}) US=({su.pos[0]:.1f},{su.pos[1]:.1f},{su.pos[2]:.1f},0x{su.action:08x}) JP_c={sj.coins} US_c={su.coins} JP_rc={sj.red_coins} US_rc={su.red_coins}")
    if first_pos_diff is not None and u in range(first_pos_diff, first_pos_diff + 15):
        print(f"    u={u} (rel={u-35123}) d={d:.2f} JP=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f},0x{sj.action:08x}) US=({su.pos[0]:.1f},{su.pos[1]:.1f},{su.pos[2]:.1f},0x{su.action:08x})")

print(f"END: u={sess.u_idx} j={len(sess.jp_pads)} (visit_len={len(sess.jp_pads)-len(v026_pads)}, us_len={37559-34685}, delta={len(sess.jp_pads)-len(v026_pads)-(37559-34685):+d})")
print(f"  JP: lvl={sess.sj.level}.{sess.sj.area} st={sess.sj.stars} c={sess.sj.coins} rc={sess.sj.red_coins} bbh_mask=0x{sess.sj.course_stars[4]:02x} pos={sess.sj.pos}")
print(f"  US: lvl={sess.su.level}.{sess.su.area} st={sess.su.stars} c={sess.su.coins} rc={sess.su.red_coins} bbh_mask=0x{sess.su.course_stars[4]:02x} pos={sess.su.pos}")
