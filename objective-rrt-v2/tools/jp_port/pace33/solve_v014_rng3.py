#!/usr/bin/env python3
"""Fast 4-thread V014 WF 100c+S4 solver: finds lowest-cost RNG hitting 100/100 (or >=95/100 + 8/8 reds at rel=1171!)."""
import multiprocessing as mp
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as P
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

_W = {}


def _init_worker(u_rom, j_rom, us_tuples, ctx):
    us_gen = SM64GameGenerator.from_file(u_rom)
    jp_gen = SM64GameGenerator.from_file(j_rom)
    _W["us_gen"] = us_gen
    _W["jp_gen"] = jp_gen
    _W["cu"] = us_gen.create_game()
    _W["cj"] = jp_gen.create_game()
    _W["us_pads"] = [GamePad(b, sx, sy) for b, sx, sy in us_tuples]
    _W["ctx"] = ctx


def _eval_v14_batch(jobs):
    ctx = _W["ctx"]
    us_gen, jp_gen = _W["us_gen"], _W["jp_gen"]
    cu, cj = _W["cu"], _W["cj"]
    us_pads = _W["us_pads"]
    v14 = ctx["v14"]
    u14_e, u14_t = ctx["u14_e"], ctx["u14_t"]
    exp14, exp14_a = ctx["exp14"], ctx["exp14_a"]
    us_cs13, us_sf13 = ctx["us_cs13"], ctx["us_sf13"]
    jp_cs13, jp_sf13 = ctx["jp_cs13"], ctx["jp_sf13"]

    out = []
    for tag, cost, jc_e, pb_e, r14 in jobs:
        C.restore_mutable(us_gen, cu, ctx["uc14e"])
        C.restore_mutable(jp_gen, cj, jc_e)
        sess = C.LockstepSession(cu, u14_e, cj, us_pads, jp_pads_out=[], prev_jp_btn=pb_e, jp_gen=jp_gen)
        failed = False
        c1170 = 0
        rc1170 = 0
        d1170 = 9999.0
        while sess.u_idx < u14_t:
            sess.step_once()
            rel = sess.u_idx - u14_e
            if rel == 200 and sess.sj.pos_dist(sess.su) > 15.0:
                failed = True
                break
            if rel == 975 and sess.sj.pos_dist(sess.su) > 60.0:
                failed = True
                break
            if rel == 1171:
                c1170 = sess.sj.coins
                rc1170 = sess.sj.red_coins
                d1170 = sess.sj.pos_dist(sess.su)
        if failed:
            continue
        req_sb = C.target_star_bits(us_cs13, sess.su.course_stars)
        req_sf = C.target_sf_bits(us_sf13, sess.su.save_flags)
        P.finish_visit_tail(sess, v14, exp14, req_sb, req_sf, jp_cs13, jp_sf13, max_extra=45)
        passed = C.check_visit_passed(
            v14, sess.su, sess.sj, us_cs13, us_sf13, jp_cs13, jp_sf13,
            expected_next_level=exp14, expected_next_area=exp14_a,
        )
        out.append({
            "tag": tag, "cost": cost, "rng": r14,
            "c1170": c1170, "rc1170": rc1170, "d1170": round(d1170, 2),
            "coins": sess.sj.coins, "rc": sess.sj.red_coins, "stars": sess.sj.stars,
            "end_d": round(sess.sj.pos_dist(sess.su), 2), "passed": passed,
        })
    return out


def main():
    t0 = time.time()
    visits, next_lvl, next_area = P.load_route()
    v12, v13, v14 = visits[12], visits[13], visits[14]
    u12_e, u12_t = v12["entry_frame"], v12["exit_frame"] + 2
    u13_e, u13_t = v13["entry_frame"], v13["exit_frame"] + 2
    u14_e, u14_t = v14["entry_frame"], v14["exit_frame"] + 2
    exp12, exp12_a = next_lvl.get(v12["exit_frame"]), next_area.get(v12["exit_frame"])
    exp13, exp13_a = next_lvl.get(v13["exit_frame"]), next_area.get(v13["exit_frame"])
    exp14, exp14_a = next_lvl.get(v14["exit_frame"]), next_area.get(v14["exit_frame"])

    hdr, us_pads = C.load_m64(C.US_M64)
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)

    # Start from end of V011 so we can wait w12 in V012 WF AND w13 in V013 WF AND z14 in V014 Castle!
    g_us11, u11, g_jp11, jp11, _ = P.replay_to_visit_end(us_gen, jp_gen, us_pads, 11)
    su11, sj11 = C.FastState(g_us11, C.US), C.FastState(g_jp11, C.JP)
    us_cs11, us_sf11, jp_cs11, jp_sf11 = su11.course_stars, su11.save_flags, sj11.course_stars, sj11.save_flags

    # Walk to V012 WF playable frame
    sess0 = C.LockstepSession(g_us11, u11, g_jp11, us_pads, jp_pads_out=[], prev_jp_btn=jp11[-1].button, jp_gen=jp_gen)
    while sess0.u_idx < u12_e + 85 and not (sess0.sj.level == 24 and sess0.sj.action not in (0x1300, 0x1924, 0x1325)):
        sess0.step_once()
    u12_s = sess0.u_idx
    pre12 = list(sess0.jp_pads)
    uc12, jc12, pb12 = C.dump_mutable(us_gen, g_us11), C.dump_mutable(jp_gen, g_jp11), sess0.prev_jp_btn

    # Reference US snapshots
    g_u = us_gen.create_game()
    C.restore_mutable(us_gen, g_u, uc12)
    su_r = C.FastState(g_u, C.US)
    for k in range(u12_s, u12_t):
        g_u.step_game(us_pads[k])
    req_sb12, req_sf12 = C.target_star_bits(us_cs11, su_r.course_stars), C.target_sf_bits(us_sf11, su_r.save_flags)
    us_cs12, us_sf12 = su_r.course_stars, su_r.save_flags
    for k in range(u12_t, u13_t):
        g_u.step_game(us_pads[k])
    req_sb13, req_sf13 = C.target_star_bits(us_cs12, su_r.course_stars), C.target_sf_bits(us_sf12, su_r.save_flags)
    us_cs13, us_sf13 = su_r.course_stars, su_r.save_flags
    for k in range(u13_t, u14_e):
        g_u.step_game(us_pads[k])
    uc14e = C.dump_mutable(us_gen, g_u)

    # Reference jp_cs/sf
    _, jp12_ref = C.load_m64(P.ckpt_path(12))
    g_j = jp_gen.create_game()
    for p in jp12_ref:
        g_j.step_game(p)
    sj_r = C.FastState(g_j, C.JP)
    jp_cs12, jp_sf12 = sj_r.course_stars, sj_r.save_flags
    _, jp13_ref = C.load_m64(P.ckpt_path(13))
    g_j = jp_gen.create_game()
    for p in jp13_ref:
        g_j.step_game(p)
    sj_r = C.FastState(g_j, C.JP)
    jp_cs13, jp_sf13 = sj_r.course_stars, sj_r.save_flags

    # Harvest unique V012 exit RNGs by waiting w12 = 0..45 on V012 WF playable frame!
    # Wait: in V012 WF, check if waiting w12 changes rng! (Only keep unique rngs!)
    cu_l, cj_l = us_gen.create_game(), jp_gen.create_game()
    v12_snaps = {}
    for w12 in range(0, 45):
        C.restore_mutable(us_gen, cu_l, uc12)
        C.restore_mutable(jp_gen, cj_l, jc12)
        s = C.LockstepSession(cu_l, u12_s, cj_l, us_pads, jp_pads_out=[], prev_jp_btn=pb12, jp_gen=jp_gen)
        for _ in range(w12):
            s._step_jp(C.NEUTRAL_PAD)
        while s.u_idx < u12_t:
            s.step_once()
        P.finish_visit_tail(s, v12, exp12, req_sb12, req_sf12, jp_cs11, jp_sf11, max_extra=45)
        if s.sj.stars != 14 or s.sj.level != 6 or s.sj.pos_dist(s.su) > 5.0:
            continue
        r12 = s.sj.rng
        if r12 not in v12_snaps:
            # Walk to V013 WF playable frame
            seg12 = pre12 + list(s.jp_pads)
            pre13_start = len(s.jp_pads)
            while s.u_idx < u13_e + 85 and not (s.sj.level == 24 and s.sj.action not in (0x1300, 0x1924, 0x1325)):
                s.step_once()
            v12_snaps[r12] = (w12, C.dump_mutable(us_gen, cu_l), C.dump_mutable(jp_gen, cj_l), s.u_idx, s.prev_jp_btn, seg12, list(s.jp_pads[pre13_start:]))
    print(f"V012 unique exit RNGs: {len(v12_snaps)} in {time.time()-t0:.1f}s", flush=True)

    # Expand through V013 (w13 = 0..35) -> unique V013 exit RNGs!
    v13_snaps = {}
    for r12, (w12, uc13s, jc13s, u13s, pb13s, seg12, pre13) in sorted(v12_snaps.items(), key=lambda kv: kv[1][0]):
        for w13 in range(0, 35):
            if w12 + w13 > 42:
                continue
            C.restore_mutable(us_gen, cu_l, uc13s)
            C.restore_mutable(jp_gen, cj_l, jc13s)
            s = C.LockstepSession(cu_l, u13s, cj_l, us_pads, jp_pads_out=[], prev_jp_btn=pb13s, jp_gen=jp_gen)
            for _ in range(w13):
                s._step_jp(C.NEUTRAL_PAD)
            while s.u_idx < u13_t:
                s.step_once()
            P.finish_visit_tail(s, v13, exp13, req_sb13, req_sf13, jp_cs12, jp_sf12, max_extra=50)
            if s.sj.stars != 15 or s.sj.level != 6 or s.sj.pos_dist(s.su) > 5.0:
                continue
            r13 = s.sj.rng
            c13 = w12 + w13
            if r13 not in v13_snaps or c13 < v13_snaps[r13][0]:
                v13_snaps[r13] = (c13, w12, w13, C.dump_mutable(us_gen, cu_l), C.dump_mutable(jp_gen, cj_l), s.prev_jp_btn, seg12, pre13 + list(s.jp_pads))
    print(f"V013 unique exit RNGs: {len(v13_snaps)} in {time.time()-t0:.1f}s", flush=True)

    # Expand through V014 Castle with z14 in [0, 1, 2, 3]
    seen_r14 = {}
    for r13, (c13, w12, w13, uc13t, jc13t, pb13t, seg12, seg13) in sorted(v13_snaps.items(), key=lambda kv: kv[1][0]):
        for z14 in (0, 1, 2, 3):
            C.restore_mutable(us_gen, cu_l, uc13t)
            C.restore_mutable(jp_gen, cj_l, jc13t)
            s = C.LockstepSession(cu_l, u13_t, cj_l, us_pads, jp_pads_out=[], prev_jp_btn=pb13t, jp_gen=jp_gen)
            z_done = False
            while s.u_idx < u14_e:
                if not z_done and z14 > 0 and s.u_idx == 18328 and s.sj.level == 6:
                    for _ in range(z14):
                        s._step_jp(GamePad(0x2000, 0, 127))
                    z_done = True
                s.step_once()
            if s.sj.level != 24:
                continue
            r14 = s.sj.rng
            cost = c13 + z14
            if r14 not in seen_r14 or cost < seen_r14[r14][0]:
                seen_r14[r14] = (cost, f"w{w12}_{w13}_z{z14}", C.dump_mutable(jp_gen, cj_l), s.prev_jp_btn, seg12, seg13, list(s.jp_pads))

    jobs = [
        (tag, cost, jc_e, pb_e, r14)
        for r14, (cost, tag, jc_e, pb_e, _, _, _) in sorted(seen_r14.items(), key=lambda kv: kv[1][0])
    ]
    print(f"Evaluating {len(jobs)} UNIQUE V014 entry RNGs (cost {jobs[0][1]}..{jobs[-1][1]}f) on 4 workers...", flush=True)

    ctx = {
        "v14": v14, "u14_e": u14_e, "u14_t": u14_t,
        "exp14": exp14, "exp14_a": exp14_a,
        "us_cs13": us_cs13, "us_sf13": us_sf13, "jp_cs13": jp_cs13, "jp_sf13": jp_sf13,
        "uc14e": uc14e,
    }
    us_tuples = C.pads_to_tuples(us_pads)
    winner = None
    best_95 = None
    mp_ctx = mp.get_context("spawn")
    with mp_ctx.Pool(4, initializer=_init_worker, initargs=(C.US_ROM, C.JP_ROM, us_tuples, ctx)) as pool:
        for start in range(0, len(jobs), 48):
            wave = jobs[start:start + 48]
            chunks = [wave[i::4] for i in range(4)]
            for res in pool.map(_eval_v14_batch, chunks):
                for h in res:
                    print(
                        f"  [REL975 OK] tag={h['tag']:12s} cost={h['cost']:2d}f rng={h['rng']:5d} "
                        f"@1171=(c={h['c1170']:3d},rc={h['rc1170']}/8,d={h['d1170']:5.1f}) "
                        f"end=(c={h['coins']:3d},st={h['stars']}/17,d={h['end_d']:.1f}) PASS={h['passed']}",
                        flush=True,
                    )
                    if h["passed"] and (winner is None or h["cost"] < winner["cost"]):
                        winner = h
                    if h["rc1170"] == 8 and h["d1170"] < 15.0:
                        if best_95 is None or (h["c1170"], -h["cost"]) > (best_95["c1170"], -best_95["cost"]):
                            best_95 = h
            if winner is not None:
                break

    print(f"Done in {time.time()-t0:.1f}s: winner={winner} best_95={best_95}", flush=True)
    if winner is not None:
        r14_w = winner["rng"]
        cost, tag, jc_e, pb_e, seg12, seg13, seg14_hub = seen_r14[r14_w]
        # Commit V012, V013, V014!
        g_us, u_idx, g_jp, jp_pads, _ = P.replay_to_visit_end(us_gen, jp_gen, us_pads, 11)
        full12 = list(jp_pads) + seg12
        for p in seg12:
            g_jp.step_game(p)
        while u_idx < u12_t:
            g_us.step_game(us_pads[u_idx])
            u_idx += 1
        sess = C.LockstepSession(g_us, u12_t, g_jp, us_pads, jp_pads_out=full12, prev_jp_btn=full12[-1].button, jp_gen=jp_gen)
        records = [r for r in P.load_progress()["visits"] if r["visit_idx"] < 12]
        records = P.commit_visit(hdr, records, 12, v12, sess, us_cs11, us_sf11, jp_cs11, jp_sf11, exp12, exp12_a, f"S1_rng_{tag}", dialogs_delta=0)
        us_cs12_l, us_sf12_l, jp_cs12_l, jp_sf12_l = sess.su.course_stars, sess.su.save_flags, sess.sj.course_stars, sess.sj.save_flags
        for p in seg13:
            sess._step_jp(p)
        while sess.u_idx < u13_t:
            sess._step_us()
        records = P.commit_visit(hdr, records, 13, v13, sess, us_cs12_l, us_sf12_l, jp_cs12_l, jp_sf12_l, exp13, exp13_a, f"S1_rng_{tag}", dialogs_delta=0)
        us_cs13_l, us_sf13_l, jp_cs13_l, jp_sf13_l = sess.su.course_stars, sess.su.save_flags, sess.sj.course_stars, sess.sj.save_flags
        for p in seg14_hub:
            sess._step_jp(p)
        while sess.u_idx < u14_e:
            sess._step_us()
        while sess.u_idx < u14_t:
            sess.step_once()
        req_sb14 = C.target_star_bits(us_cs13_l, sess.su.course_stars)
        req_sf14 = C.target_sf_bits(us_sf13_l, sess.su.save_flags)
        P.finish_visit_tail(sess, v14, exp14, req_sb14, req_sf14, jp_cs13_l, jp_sf13_l, max_extra=45)
        P.commit_visit(hdr, records, 14, v14, sess, us_cs13_l, us_sf13_l, jp_cs13_l, jp_sf13_l, exp14, exp14_a, f"S1_lockstep_rng_{tag}", dialogs_delta=11)


if __name__ == "__main__":
    main()
