#!/usr/bin/env python3
"""Frame-by-frame divergence trace of V057 (JP untouched v056.m64 vs US 7310M)
to pinpoint the EXACT frame, level, area, coins, pos, and enemy causing failure!
"""
import json, os, sys, time
BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator

def main():
    sr = json.load(open(os.path.join(BASE, "tools/jp_port/sync_report.json")))["per_visit_audit"]
    v57 = sr[57]
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    _, jp_v56_pads = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v056.m64"))

    g_us = us_gen.create_game(); su = jc.FastState(g_us, jc.US)
    for f in range(71022): g_us.step_game(us_pads[f])
    g_jp = jp_gen.create_game(); sj = jc.FastState(g_jp, jc.JP)
    for p in jp_v56_pads: g_jp.step_game(p)

    sess = jc.LockstepSession(g_us, 71022, g_jp, us_pads, jp_pads_out=list(jp_v56_pads), prev_jp_btn=0, jp_gen=jp_gen)
    prev_uc = su.coins
    prev_jc = sj.coins
    prev_la = (su.level, su.area)
    first_dist_gt1 = None
    first_coin_diff = None
    milestones = []
    while sess.u_idx < 73558:
        sess.step_once()
        rel = sess.u_idx - 71022
        d = su.pos_dist(sj)
        if (su.level, su.area) != prev_la:
            milestones.append(f"TRANS rel={rel} u={sess.u_idx} j={len(sess.jp_pads)} US=L{su.level}A{su.area}(c={su.coins},st={su.stars}) JP=L{sj.level}A{sj.area}(c={sj.coins},st={sj.stars}) d={d:.1f}")
            prev_la = (su.level, su.area)
        if first_dist_gt1 is None and d > 1.0:
            first_dist_gt1 = (rel, sess.u_idx, len(sess.jp_pads), d, su.coins, sj.coins, hex(su.action), hex(sj.action), [round(x,1) for x in su.pos], [round(x,1) for x in sj.pos], su.level, su.area)
        if first_coin_diff is None and su.coins != sj.coins:
            first_coin_diff = (rel, sess.u_idx, len(sess.jp_pads), d, su.coins, sj.coins, hex(su.action), hex(sj.action), [round(x,1) for x in su.pos], [round(x,1) for x in sj.pos], su.level, su.area)
        if rel % 250 == 0:
            milestones.append(f"rel={rel:4d} u={sess.u_idx} j={len(sess.jp_pads)} US=L{su.level}A{su.area}(c={su.coins:3d},st={su.stars}) JP=L{sj.level}A{sj.area}(c={sj.coins:3d},st={sj.stars}) d={d:.1f} act_u={hex(su.action)} act_j={hex(sj.action)}")
    print("first_dist_gt1:", first_dist_gt1)
    print("first_coin_diff:", first_coin_diff)
    for m in milestones:
        print(" ", m)
    print(f"END u={sess.u_idx} j={len(sess.jp_pads)} US=L{su.level}A{su.area}(c={su.coins},st={su.stars},cs={hex(su.course_stars[7])}) JP=L{sj.level}A{sj.area}(c={sj.coins},st={sj.stars},cs={hex(sj.course_stars[7])}) d={su.pos_dist(sj):.1f}")

if __name__ == "__main__":
    main()
