#!/usr/bin/env python3
"""Trace exact frame where V070 JP coin count diverges from US (99 vs 100), and inspect hub entry 293f."""
import os
import sys

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(ROOT, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

def main():
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    _, jp_prev = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v069.m64"))
    _, jp_curr = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v070.m64"))

    jg = jp_gen.create_game()
    sj = jc.FastState(jg, jc.JP)
    for i in range(len(jp_prev)): jg.step_game(jp_prev[i])
    sj.refresh_base()
    # Trace JP hub in chain/v070 (125106..125399)
    print("=== JP Hub in chain/v070 (125106..125399) ===")
    for i in range(len(jp_prev), len(jp_prev) + 305):
        jg.step_game(jp_curr[i])
        rel = i + 1 - len(jp_prev)
        if rel in (1, 15, 30, 60, 100, 140, 160, 175, 185, 200, 220, 240, 250, 270, 290, 293) or (sj.level == 36 and sj.area == 1):
            print(f"  jp_hub rel={rel:3d} L{sj.level}A{sj.area} act={sj.act} mact={hex(sj.action)} pos={tuple(round(v,1) for v in sj.pos)}")
            if sj.level == 36 and sj.area == 1:
                jp_enter_idx = i + 1
                break

    ug = us_gen.create_game()
    su = jc.FastState(ug, jc.US)
    for i in range(87566): ug.step_game(us_pads[i])
    su.refresh_base()

    sess = jc.LockstepSession(ug, 87566, jg, us_pads, jp_gen=jp_gen)
    prev_jc, prev_uc = 0, 0
    print("\n=== V070 Course Coin & Pos Sync Trace ===")
    for step in range(2560):
        if sess.u_idx >= 90117: break
        sess.step_once()
        jc_c, uc_c = sj.coins, su.coins
        if jc_c != uc_c and (jc_c != prev_jc or uc_c != prev_uc):
            print(f"  COIN DIFF jp_rel={len(sess.jp_pads):4d} us_rel={sess.u_idx-87566:4d} L{sj.level}A{sj.area} jp_c={jc_c} us_c={uc_c} rc={sj.red_coins}/{su.red_coins} d={sj.pos_dist(su):.2f} jp_pos={tuple(round(v,1) for v in sj.pos)} jp_act={hex(sj.action)} us_act={hex(su.action)}")
        if 2300 <= (sess.u_idx - 87566) <= 2360:
            print(f"  LATE jp_rel={len(sess.jp_pads):4d} us_rel={sess.u_idx-87566:4d} jp_c={jc_c} us_c={uc_c} rc={sj.red_coins}/{su.red_coins} st={sj.stars}/{su.stars} d={sj.pos_dist(su):.2f} jp_act={hex(sj.action)} us_act={hex(su.action)} jp_pos={tuple(round(v,1) for v in sj.pos)} us_pos={tuple(round(v,1) for v in su.pos)}")
        prev_jc, prev_uc = jc_c, uc_c

if __name__ == "__main__":
    main()
