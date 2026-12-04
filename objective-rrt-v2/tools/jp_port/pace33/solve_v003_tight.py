#!/usr/bin/env python3
"""Solve V003 CCM S2 tightly from pace33/v002.m64 via ACT_SPAWN_NO_SPIN_LANDING sync + S3 hops + fast JP star grab."""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as P
import jp_core as C
from splicer import SplicerPool
from sm64_binds import SM64GameGenerator, GamePad

BTN_A, BTN_B, BTN_Z = 0x8000, 0x4000, 0x2000


def steer_pad(sim, gx, gz, btns=0, mag=127):
    mx, my, mz = sim.pos
    cam = sim.lakitu_yaw
    dx, dz = gx - mx, gz - mz
    wyaw = math.atan2(dx, dz)
    cy = (cam / 65536.0) * 2.0 * math.pi
    rel = wyaw - cy
    sx = int(round(mag * math.sin(rel)))
    sy = int(round(-mag * math.cos(rel)))
    return GamePad(btns, max(-128, min(127, sx)), max(-128, min(127, sy)))


def main():
    visits, next_lvl, next_area = P.load_route()
    v3 = visits[3]
    u_target = v3["exit_frame"] + 2
    exp_next = next_lvl.get(v3["exit_frame"])
    exp_next_area = next_area.get(v3["exit_frame"])

    hdr, us_pads = C.load_m64(C.US_M64)
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    cu, cj = us_gen.create_game(), jp_gen.create_game()

    g_us0, u0, g_jp0, jp0, _ = P.replay_to_visit_end(us_gen, jp_gen, us_pads, 2)
    su0, sj0 = C.FastState(g_us0, C.US), C.FastState(g_jp0, C.JP)
    us_cs0, us_sf0, jp_cs0, jp_sf0 = su0.course_stars, su0.save_flags, sj0.course_stars, sj0.save_flags
    print(f"V002 end: JP={len(jp0)} US={u0} cum={len(jp0)-u0:+d}f", flush=True)

    # Walk to u=7170 with extra=2 sync at u=7125 (ACT_SPAWN_NO_SPIN_LANDING)
    sess0 = C.LockstepSession(g_us0, u0, g_jp0, us_pads, jp_pads_out=[], prev_jp_btn=jp0[-1].button, jp_gen=jp_gen)
    synced = False
    while sess0.u_idx < 7170:
        if not synced and sess0.u_idx == 7125 and sess0.sj.level == 5:
            for _ in range(2):
                sess0._step_jp(C.NEUTRAL_PAD)
            synced = True
        sess0.step_once()

    cur_pads = list(sess0.jp_pads)
    cur_uc = C.dump_mutable(us_gen, g_us0)
    cur_jc = C.dump_mutable(jp_gen, g_jp0)
    cur_ui = sess0.u_idx
    cur_pb = sess0.prev_jp_btn

    pool = SplicerPool(workers=4)
    d58_sess = None
    pre_d58_pads = None
    try:
        for hop, W in enumerate([45, 45, 50, 50, 50]):
            hres = pool.run_strategy3_hop(
                us_gen, jp_gen, cu, cj, cur_uc, cur_jc, cur_ui, u_target, us_pads, v3, exp_next,
                us_cs0, us_sf0, jp_cs0, jp_sf0, cur_pb,
                window_len=W, pop_size=88, generations=32, seed=307 + hop * 71, time_budget=12.0,
                exp_next_area=exp_next_area, max_extra_len=6 if hop <= 1 else 3,
            )
            pd_v = hres.get("best_pd")
            ls_v = hres.get("best_loss")
            ur_v = hres.get("u_rejoin")
            print(f"hop={hop} W={W}: pd={pd_v} loss={ls_v} u_rej={ur_v}", flush=True)

            C.restore_mutable(us_gen, g_us0, cur_uc)
            C.restore_mutable(jp_gen, g_jp0, cur_jc)
            sess = C.LockstepSession(g_us0, cur_ui, g_jp0, us_pads, jp_pads_out=[], prev_jp_btn=cur_pb, jp_gen=jp_gen)
            seq_hop = hres["jp_tuples"] if hres["passed"] else hres["best_seq"]
            for b, sx, sy in seq_hop:
                sess._step_jp(GamePad(b, sx, sy))
            while sess.u_idx < (u_target if hres["passed"] else ur_v):
                sess._step_us()

            cur_pads = cur_pads + list(sess.jp_pads)
            cur_uc = C.dump_mutable(us_gen, g_us0)
            cur_jc = C.dump_mutable(jp_gen, g_jp0)
            cur_ui = sess.u_idx
            cur_pb = sess.prev_jp_btn
            print(
                f"  after hop {hop}: u={cur_ui} jp={len(jp0)+len(cur_pads)} "
                f"d={sess.sj.pos_dist(sess.su):.2f} U_h={sess.su.held_obj!=0} J_h={sess.sj.held_obj!=0} "
                f"U_act={hex(sess.su.action)} J_act={hex(sess.sj.action)}",
                flush=True,
            )

            for pd in (None, (0.20, 1.0, 35.0), (0.35, 1.6, 55.0)):
                C.restore_mutable(us_gen, g_us0, cur_uc)
                C.restore_mutable(jp_gen, g_jp0, cur_jc)
                tsess = C.LockstepSession(
                    g_us0, cur_ui, g_jp0, us_pads, jp_pads_out=[], prev_jp_btn=cur_pb, jp_gen=jp_gen, pd_gain=pd
                )
                while tsess.u_idx < 7450 and tsess.sj.dialog != 58:
                    if tsess.u_idx >= 7368:
                        tsess.pd_gain = None
                    tsess.step_once()
                if tsess.sj.dialog == 58:
                    print(
                        f"  LOCKED TO D58!! pd={pd} u={tsess.u_idx} jp={len(jp0)+len(cur_pads)+len(tsess.jp_pads)} "
                        f"cum={len(jp0)+len(cur_pads)+len(tsess.jp_pads)-tsess.u_idx:+d}f "
                        f"held={tsess.sj.held_obj!=0} d={tsess.sj.pos_dist(tsess.su):.2f}",
                        flush=True,
                    )
                    pre_d58_pads = list(cur_pads)
                    d58_sess = tsess
                    break
            if d58_sess is not None:
                break
    finally:
        pool.close()

    if d58_sess is None:
        print("FAILED to lock onto D58!", flush=True)
        return

    # Mash D58 cleanly
    while d58_sess.sj.dialog != -1 or (d58_sess.sj.time_stop & 0x04) or d58_sess.sj.action == 0x20001306:
        d58_sess._step_jp(C.save_menu_mash_pad(d58_sess.sj, d58_sess.prev_jp_btn))

    held_after = d58_sess.sj.held_obj != 0
    pads_d = pre_d58_pads + list(d58_sess.jp_pads)
    print(
        f"Post-D58: jp={len(jp0)+len(pads_d)} held_after={held_after} "
        f"pos={[round(x,1) for x in d58_sess.sj.pos]} act={hex(d58_sess.sj.action)}",
        flush=True,
    )

    tx, ty, tz = 3501.6, -4300.0, 4653.4
    snap_d = C.dump_mutable(jp_gen, d58_sess.g_jp)
    sj = d58_sess.sj

    best_v3 = None
    for pre_j in ([0, 2, 4, 6, 8, 99] if not held_after else [99]):
        for post_j in [0, 1, 2, 3, 5]:
            for j1h in [2, 4, 7, 10]:
                for j2_gap in [2, 4, 6, 99]:
                    C.restore_mutable(jp_gen, d58_sess.g_jp, snap_d)
                    sj.refresh_base()
                    tseq = []
                    ts74 = False
                    pf = 0
                    af = 0
                    pb2 = d58_sess.prev_jp_btn
                    for _ in range(210):
                        if sj.stars > 4:
                            ef = 0
                            while sj.level != 6 and ef < 160:
                                ep = (
                                    C.save_menu_mash_pad(sj, pb2)
                                    if (sj.in_save_menu() or sj.in_blocking_dialog())
                                    else C.NEUTRAL_PAD
                                )
                                d58_sess.g_jp.step_game(ep)
                                tseq.append(ep)
                                pb2 = ep.button
                                ef += 1
                            if sj.level == 6:
                                tot = len(jp0) + len(pads_d) + len(tseq)
                                if best_v3 is None or tot < best_v3[0]:
                                    best_v3 = (tot, pre_j, post_j, j1h, j2_gap, pf, af, ef, pads_d + tseq)
                            break
                        if sj.time_stop == 74:
                            ts74 = True
                            p = C.NEUTRAL_PAD
                        elif not ts74:
                            if held_after:
                                p = C.NEUTRAL_PAD
                            else:
                                btns = BTN_A if (pre_j <= pf < pre_j + 6) else 0
                                p = steer_pad(sj, tx, tz, btns)
                                pf += 1
                        else:
                            if sj.action == 0x387:
                                p = C.NEUTRAL_PAD
                            else:
                                j2_s = post_j + j1h + j2_gap
                                btns = BTN_A if (post_j <= af < post_j + j1h or j2_s <= af < j2_s + 12) else 0
                                p = steer_pad(sj, tx, tz, btns)
                                af += 1
                        d58_sess.g_jp.step_game(p)
                        tseq.append(p)
                        pb2 = p.button

    if best_v3 is None:
        print("FAILED to grab JP star!", flush=True)
        return

    print(f"BEST V003: {best_v3[:8]} cum_delta={best_v3[0]-u_target:+d}f!!", flush=True)
    g_us, u_idx, g_jp, jp_pads, _ = P.replay_to_visit_end(us_gen, jp_gen, us_pads, 2)
    full_v3 = list(jp_pads) + best_v3[8]
    for p in best_v3[8]:
        g_jp.step_game(p)
    while u_idx < u_target:
        g_us.step_game(us_pads[u_idx])
        u_idx += 1
    sess2 = C.LockstepSession(g_us, u_target, g_jp, us_pads, jp_pads_out=full_v3, prev_jp_btn=full_v3[-1].button, jp_gen=jp_gen)
    records = [r for r in P.load_progress()["visits"] if r["visit_idx"] < 3]
    P.commit_visit(
        hdr, records, 3, v3, sess2,
        us_cs0, us_sf0, jp_cs0, jp_sf0,
        exp_next, exp_next_area,
        f"v003_sync2_s3_h{int(held_after)}_pre{best_v3[1]}_dj", dialogs_delta=0,
    )


if __name__ == "__main__":
    main()
