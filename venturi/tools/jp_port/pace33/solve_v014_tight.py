#!/usr/bin/env python3
"""Solve V014 WF 100c+S4 tightly from w13=7, z14=1 (bit-exact to rel=950!) via surgical S3 hop at rel=938."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as P
import jp_core as C
from splicer import SplicerPool
from sm64_binds import SM64GameGenerator, GamePad


def main():
    visits, next_lvl, next_area = P.load_route()
    v13, v14 = visits[13], visits[14]
    u13_e, u13_t = v13["entry_frame"], v13["exit_frame"] + 2
    u14_e, u14_t = v14["entry_frame"], v14["exit_frame"] + 2
    exp13, exp13_a = next_lvl.get(v13["exit_frame"]), next_area.get(v13["exit_frame"])
    exp14, exp14_a = next_lvl.get(v14["exit_frame"]), next_area.get(v14["exit_frame"])
    hdr, us_pads = C.load_m64(C.US_M64)
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    cu, cj = us_gen.create_game(), jp_gen.create_game()

    g_us, u12, g_jp, jp12, _ = P.replay_to_visit_end(us_gen, jp_gen, us_pads, 12)
    su, sj = C.FastState(g_us, C.US), C.FastState(g_jp, C.JP)
    us_cs12, us_sf12, jp_cs12, jp_sf12 = su.course_stars, su.save_flags, sj.course_stars, sj.save_flags
    sess = C.LockstepSession(g_us, u12, g_jp, us_pads, jp_pads_out=list(jp12), prev_jp_btn=jp12[-1].button, jp_gen=jp_gen)
    w13_done = False
    while sess.u_idx < u13_t:
        if not w13_done and sess.sj.level == 24 and sess.sj.action == 0xc400201:
            for _ in range(7):
                sess._step_jp(C.NEUTRAL_PAD)
            w13_done = True
        sess.step_once()
    req_sb13 = C.target_star_bits(us_cs12, sess.su.course_stars)
    req_sf13 = C.target_sf_bits(us_sf12, sess.su.save_flags)
    P.finish_visit_tail(sess, v13, exp13, req_sb13, req_sf13, jp_cs12, jp_sf12, max_extra=45)
    v13_full = list(sess.jp_pads)
    us_cs13, us_sf13, jp_cs13, jp_sf13 = sess.su.course_stars, sess.su.save_flags, sess.sj.course_stars, sess.sj.save_flags

    # Walk bit-exact up to rel=938 (u=19350, d=0.00!)
    z_done = False
    while sess.u_idx < u14_e + 938:
        if not z_done and sess.u_idx == 18328 and sess.sj.level == 6:
            sess._step_jp(GamePad(0x2000, 0, 127))
            z_done = True
        sess.step_once()
    pre14_full = list(sess.jp_pads)
    u_hop = sess.u_idx
    uc_h, jc_h, pb_h = C.dump_mutable(us_gen, g_us), C.dump_mutable(jp_gen, g_jp), sess.prev_jp_btn
    print(f"At rel={u_hop-u14_e} (u={u_hop}): d={sess.sj.pos_dist(sess.su):.2f} c={sess.sj.coins}/70 rc={sess.sj.red_coins}/6", flush=True)

    # Print rel=946..962 to see exact cause of divergence at rel=951!
    C.restore_mutable(us_gen, cu, uc_h)
    C.restore_mutable(jp_gen, cj, jc_h)
    stmp = C.LockstepSession(cu, u_hop, cj, us_pads, jp_pads_out=[], prev_jp_btn=pb_h, jp_gen=jp_gen)
    while stmp.u_idx < u14_e + 962:
        stmp.step_once()
        if stmp.u_idx >= u14_e + 946:
            print(
                f"  rel={stmp.u_idx-u14_e} d={stmp.sj.pos_dist(stmp.su):6.2f} "
                f"U_act={hex(stmp.su.action):9s} J_act={hex(stmp.sj.action):9s} "
                f"U_c={stmp.su.coins} J_c={stmp.sj.coins}",
                flush=True,
            )

    pool = SplicerPool(workers=4)
    solved = None
    try:
        for W in (36, 54, 80):
            hres = pool.run_strategy3_hop(
                us_gen, jp_gen, cu, cj, uc_h, jc_h, u_hop, u14_t, us_pads, v14, exp14,
                us_cs13, us_sf13, jp_cs13, jp_sf13, pb_h,
                window_len=W, pop_size=80, generations=28, seed=1495 + W, time_budget=14.0,
                exp_next_area=exp14_a, max_extra_len=3,
            )
            info = {k: v for k, v in hres.items() if k not in ("best_seq", "jp_tuples")}
            print(f"W={W}: {info}", flush=True)
            if hres["passed"]:
                solved = hres
                break
    finally:
        pool.close()

    if solved is None:
        print("Did not pass directly from rel=938; inspect best_pd/coins!", flush=True)
        return

    # Commit V013 and V014!
    g_us13 = us_gen.create_game()
    for p in us_pads[:u13_t]:
        g_us13.step_game(p)
    g_jp13 = jp_gen.create_game()
    for p in v13_full:
        g_jp13.step_game(p)
    sess13 = C.LockstepSession(g_us13, u13_t, g_jp13, us_pads, jp_pads_out=v13_full, prev_jp_btn=v13_full[-1].button, jp_gen=jp_gen)
    records = [r for r in P.load_progress()["visits"] if r["visit_idx"] < 13]
    records = P.commit_visit(hdr, records, 13, v13, sess13, us_cs12, us_sf12, jp_cs12, jp_sf12, exp13, exp13_a, "S1_rng_w7", dialogs_delta=0)

    full14 = pre14_full + [GamePad(b, sx, sy) for b, sx, sy in solved["jp_tuples"]]
    g_us14 = us_gen.create_game()
    for p in us_pads[:u14_t]:
        g_us14.step_game(p)
    g_jp14 = jp_gen.create_game()
    for p in full14:
        g_jp14.step_game(p)
    sess14 = C.LockstepSession(g_us14, u14_t, g_jp14, us_pads, jp_pads_out=full14, prev_jp_btn=full14[-1].button, jp_gen=jp_gen)
    m = solved["method"]
    P.commit_visit(hdr, records, 14, v14, sess14, us_cs13, us_sf13, jp_cs13, jp_sf13, exp14, exp14_a, f"S3_v14_{m}", dialogs_delta=11)


if __name__ == "__main__":
    main()
