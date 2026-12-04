#!/usr/bin/env python3
"""Build continuous JP seeds from tools/jp_port/chain/v018.m64 for V019 (BoB:100c+S2):
  1. v019_post_koopa.m64: exact Lockstep through Koopa DIALOG_005 + countdown (Koopa racing!)
  2. v019_wing_seed.m64 : continues from v019_post_koopa via PD Lockstep to grab Wing Cap (wing=1)!
Also checks if we can bridge onto u=24075/24100/24200 directly!
"""
import math
import os
import sys
import time

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, f"{ROOT}/tools/jp_port")

import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

OUT_DIR = f"{ROOT}/tools/old_star_opt/scout-6"


def main():
    us_hdr, us_pads = jc.load_m64(jc.US_M64)
    jp_hdr, v18_pads = jc.load_m64(f"{ROOT}/tools/jp_port/chain/v018.m64")

    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)

    g_us = us_gen.create_game(); su = jc.FastState(g_us, jc.US)
    for f in range(23406): g_us.step_game(us_pads[f])
    g_jp = jp_gen.create_game(); sj = jc.FastState(g_jp, jc.JP)
    for p in v18_pads: g_jp.step_game(p)

    # 1. Exact Lockstep to post-DIALOG_005 IDLE (u=23970, Koopa racing!)
    sess = jc.LockstepSession(g_us, 23406, g_jp, us_pads, jp_pads_out=[], jp_gen=jp_gen)
    while sess.u_idx < 23970:
        sess.step_once()
    post_koopa_pads = list(v18_pads) + list(sess.jp_pads)
    jc.save_m64(f"{OUT_DIR}/v019_post_koopa.m64", jp_hdr, post_koopa_pads)
    print(f"Saved v019_post_koopa.m64: len={len(post_koopa_pads)} (+{len(sess.jp_pads)}f) lv={sj.level}.{sj.area} act={sj.action:#x} pos={tuple(round(x,1) for x in sj.pos)} stars={sj.stars}")

    u_970 = jc.dump_mutable(us_gen, g_us)
    j_970 = jc.dump_mutable(jp_gen, g_jp)

    # 2. Try PD Lockstep + small da tweaks on u=23970..24105 to grab Wing Cap (wing=1) and stay close to US!
    best_wing = None
    for kp in [0.0, 0.3, 0.5, 0.8, 1.2]:
        for kd in [0.0, 0.2, 0.4]:
            for cap in [25, 45, 70]:
                if kp == 0.0 and (kd > 0 or cap != 25): continue
                jc.restore_mutable(us_gen, g_us, u_970); su.refresh_base()
                jc.restore_mutable(jp_gen, g_jp, j_970); sj.refresh_base()
                pd = (kp, kd, cap) if kp > 0 else None
                s2 = jc.LockstepSession(g_us, 23970, g_jp, us_pads, jp_pads_out=[], jp_gen=jp_gen, pd_gain=pd)
                wing_f = None
                wing_pads = None
                wing_info = None
                while s2.u_idx < 24130:
                    s2.step_once()
                    if (sj.flags & 0x08) != 0 and wing_f is None:
                        wing_f = len(s2.jp_pads)
                        wing_pads = list(s2.jp_pads)
                        wing_info = (s2.u_idx, round(su.pos_dist(sj), 1), tuple(round(x,1) for x in sj.pos), sj.coins)
                if wing_f is not None:
                    d_end = su.pos_dist(sj)
                    print(f"  WING HIT! pd={pd} at u={wing_info[0]} j=+{wing_f}f d@wing={wing_info[1]} d@24130={d_end:.1f} pos={wing_info[2]}")
                    if best_wing is None or wing_info[1] < best_wing[0]:
                        best_wing = (wing_info[1], wing_f, wing_pads, pd, wing_info)

    if best_wing is not None:
        d_w, wf, wpads, pd, winfo = best_wing
        full_wing = post_koopa_pads + wpads
        jc.save_m64(f"{OUT_DIR}/v019_wing_seed.m64", jp_hdr, full_wing)
        print(f"Saved v019_wing_seed.m64: len={len(full_wing)} (+{len(sess.jp_pads)+wf}f) pd={pd} info={winfo}")
    else:
        print("No PD hit Wing Cap automatically (use v019_post_koopa.m64 directly with atlas_search!).")


if __name__ == "__main__":
    main()
