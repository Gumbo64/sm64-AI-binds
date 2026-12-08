#!/usr/bin/env python3
"""4-thread previous-visit RNG seeder for V014 WF 100c+S4 (finds low-cost V012/V013 waits + V014 Z-dust for pure 100/100 lockstep pass!)."""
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


def _eval_batch(cands):
    ctx = _W["ctx"]
    us_gen, jp_gen = _W["us_gen"], _W["jp_gen"]
    cu, cj = _W["cu"], _W["cj"]
    us_pads = _W["us_pads"]

    v12, v13, v14 = ctx["v12"], ctx["v13"], ctx["v14"]
    u12_s, u12_t = ctx["u12_s"], ctx["u12_t"]
    u13_e, u13_t = ctx["u13_e"], ctx["u13_t"]
    u14_e, u14_t = ctx["u14_e"], ctx["u14_t"]
    exp12, exp13, exp14 = ctx["exp12"], ctx["exp13"], ctx["exp14"]
    exp14_a = ctx["exp14_a"]

    out = []
    for cost, w12, w13, z14 in cands:
        C.restore_mutable(us_gen, cu, ctx["uc12"])
        C.restore_mutable(jp_gen, cj, ctx["jc12"])
        sess = C.LockstepSession(cu, u12_s, cj, us_pads, jp_pads_out=[], prev_jp_btn=ctx["pb12"], jp_gen=jp_gen)
        for _ in range(w12):
            sess._step_jp(C.NEUTRAL_PAD)
        while sess.u_idx < u12_t:
            sess.step_once()
        P.finish_visit_tail(sess, v12, exp12, ctx["req_sb12"], ctx["req_sf12"], ctx["jp_cs11"], ctx["jp_sf11"], max_extra=40)
        if sess.sj.stars != 14 or sess.sj.level != 6 or sess.sj.pos_dist(sess.su) > 5.0:
            continue
        # Walk into V013 WF spawn
        w13_done = False
        while sess.u_idx < u13_t:
            if not w13_done and w13 > 0 and sess.sj.level == 24 and sess.sj.action == 0xc400201:
                for _ in range(w13):
                    sess._step_jp(C.NEUTRAL_PAD)
                w13_done = True
            sess.step_once()
        P.finish_visit_tail(sess, v13, exp13, ctx["req_sb13"], ctx["req_sf13"], ctx["jp_cs12"], ctx["jp_sf12"], max_extra=45)
        if sess.sj.stars != 15 or sess.sj.level != 6 or sess.sj.pos_dist(sess.su) > 5.0:
            continue
        us_cs13, us_sf13 = sess.su.course_stars, sess.su.save_flags
        jp_cs13, jp_sf13 = sess.sj.course_stars, sess.sj.save_flags

        z_done = False
        r14 = None
        while sess.u_idx < u14_e + 200:
            if not z_done and z14 > 0 and sess.u_idx == 18328 and sess.sj.level == 6:
                for _ in range(z14):
                    sess._step_jp(GamePad(0x2000, 0, 127))
                z_done = True
            sess.step_once()
            if sess.u_idx == u14_e + 2:
                if sess.sj.level != 24:
                    break
                r14 = sess.sj.rng
        if sess.u_idx < u14_e + 200 or sess.sj.level != 24:
            continue
        d200 = sess.sj.pos_dist(sess.su)
        if d200 > 15.0:
            continue
        while sess.u_idx < u14_t:
            sess.step_once()
        req_sb14 = C.target_star_bits(us_cs13, sess.su.course_stars)
        req_sf14 = C.target_sf_bits(us_sf13, sess.su.save_flags)
        P.finish_visit_tail(sess, v14, exp14, req_sb14, req_sf14, jp_cs13, jp_sf13, max_extra=45)
        passed = C.check_visit_passed(
            v14, sess.su, sess.sj, us_cs13, us_sf13, jp_cs13, jp_sf13,
            expected_next_level=exp14, expected_next_area=exp14_a,
        )
        out.append({
            "cost": cost, "w12": w12, "w13": w13, "z14": z14,
            "rng": r14, "d200": round(d200, 2),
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

    g_us11, u11, g_jp11, jp11, _ = P.replay_to_visit_end(us_gen, jp_gen, us_pads, 11)
    su11, sj11 = C.FastState(g_us11, C.US), C.FastState(g_jp11, C.JP)
    us_cs11, us_sf11, jp_cs11, jp_sf11 = su11.course_stars, su11.save_flags, sj11.course_stars, sj11.save_flags

    # Walk into V012 WF spawn (first frame after 0x1325 ends!)
    sess0 = C.LockstepSession(g_us11, u11, g_jp11, us_pads, jp_pads_out=[], prev_jp_btn=jp11[-1].button, jp_gen=jp_gen)
    while sess0.u_idx < u12_e + 85 and not (sess0.sj.level == 24 and sess0.sj.action not in (0x1300, 0x1924, 0x1325)):
        sess0.step_once()
    u12_s = sess0.u_idx
    pre12_pads = list(sess0.jp_pads)
    uc12 = C.dump_mutable(us_gen, g_us11)
    jc12 = C.dump_mutable(jp_gen, g_jp11)
    pb12 = sess0.prev_jp_btn

    # Precompute req_sb/sf for V012 & V013
    g_tmp = us_gen.create_game()
    C.restore_mutable(us_gen, g_tmp, uc12)
    st_tmp = C.FastState(g_tmp, C.US)
    for k in range(u12_s, u12_t):
        g_tmp.step_game(us_pads[k])
    req_sb12 = C.target_star_bits(us_cs11, st_tmp.course_stars)
    req_sf12 = C.target_sf_bits(us_sf11, st_tmp.save_flags)
    us_cs12_ref, us_sf12_ref = st_tmp.course_stars, st_tmp.save_flags
    for k in range(u12_t, u13_t):
        g_tmp.step_game(us_pads[k])
    req_sb13 = C.target_star_bits(us_cs12_ref, st_tmp.course_stars)
    req_sf13 = C.target_sf_bits(us_sf12_ref, st_tmp.save_flags)

    # Also get jp_cs12 / jp_sf12 from v012.m64
    _, jp12_ref = C.load_m64(P.ckpt_path(12))
    g_jref = jp_gen.create_game()
    for p in jp12_ref:
        g_jref.step_game(p)
    sj_ref = C.FastState(g_jref, C.JP)
    jp_cs12, jp_sf12 = sj_ref.course_stars, sj_ref.save_flags

    ctx = {
        "v12": v12, "v13": v13, "v14": v14,
        "u12_s": u12_s, "u12_t": u12_t, "u13_e": u13_e, "u13_t": u13_t, "u14_e": u14_e, "u14_t": u14_t,
        "exp12": exp12, "exp13": exp13, "exp14": exp14, "exp14_a": exp14_a,
        "uc12": uc12, "jc12": jc12, "pb12": pb12,
        "req_sb12": req_sb12, "req_sf12": req_sf12, "req_sb13": req_sb13, "req_sf13": req_sf13,
        "jp_cs11": jp_cs11, "jp_sf11": jp_sf11, "jp_cs12": jp_cs12, "jp_sf12": jp_sf12,
    }

    cands = [
        (w12 + w13 + z14, w12, w13, z14)
        for w12 in range(0, 12)
        for w13 in range(0, 14)
        for z14 in range(0, 3)
        if w12 + w13 + z14 <= 18
    ]
    cands.sort()
    print(f"Scanning {len(cands)} (w12, w13, z14) candidates on 4 workers...", flush=True)

    us_tuples = C.pads_to_tuples(us_pads)
    winner = None
    best_95 = None
    # Process in waves of 48 ordered by cost so we find the lowest-cost PASS first!
    mp_ctx = mp.get_context("spawn")
    with mp_ctx.Pool(4, initializer=_init_worker, initargs=(C.US_ROM, C.JP_ROM, us_tuples, ctx)) as pool:
        for start in range(0, len(cands), 48):
            wave = cands[start:start + 48]
            chunks = [wave[i::4] for i in range(4)]
            hits = []
            for res in pool.map(_eval_batch, chunks):
                hits.extend(res)
            for h in hits:
                print(
                    f"  [d200 OK] w12={h['w12']:2d} w13={h['w13']:2d} z14={h['z14']} (cost={h['cost']:2d}) "
                    f"rng={h['rng']:5d} c={h['coins']:3d}/100 rc={h['rc']}/8 st={h['stars']}/17 "
                    f"end_d={h['end_d']:.2f} PASS={h['passed']}",
                    flush=True,
                )
                if h["passed"]:
                    if winner is None or h["cost"] < winner["cost"]:
                        winner = h
                elif h["coins"] >= 95 and (best_95 is None or h["cost"] < best_95["cost"]):
                    best_95 = h
            if winner is not None:
                break

    print(f"Done in {time.time()-t0:.1f}s: winner={winner}, best_95={best_95}", flush=True)
    if winner is None:
        return

    # Replay winner cleanly and commit V012, V013, V014!
    w12, w13, z14 = winner["w12"], winner["w13"], winner["z14"]
    g_us, u_idx, g_jp, jp_pads, _ = P.replay_to_visit_end(us_gen, jp_gen, us_pads, 11)
    sess = C.LockstepSession(g_us, u_idx, g_jp, us_pads, jp_pads_out=list(jp_pads), prev_jp_btn=jp_pads[-1].button, jp_gen=jp_gen)
    w12_done = False
    while sess.u_idx < u12_t:
        if not w12_done and w12 > 0 and sess.sj.level == 24 and sess.sj.action == 0xc400201:
            for _ in range(w12):
                sess._step_jp(C.NEUTRAL_PAD)
            w12_done = True
        sess.step_once()
    P.finish_visit_tail(sess, v12, exp12, req_sb12, req_sf12, jp_cs11, jp_sf11, max_extra=40)
    records = [r for r in P.load_progress()["visits"] if r["visit_idx"] < 12]
    records = P.commit_visit(hdr, records, 12, v12, sess, us_cs11, us_sf11, jp_cs11, jp_sf11, exp12, exp12_a, f"S1_rng_w{w12}", dialogs_delta=0)

    us_cs12, us_sf12, jp_cs12, jp_sf12 = sess.su.course_stars, sess.su.save_flags, sess.sj.course_stars, sess.sj.save_flags
    w13_done = False
    while sess.u_idx < u13_t:
        if not w13_done and w13 > 0 and sess.sj.level == 24 and sess.sj.action == 0xc400201:
            for _ in range(w13):
                sess._step_jp(C.NEUTRAL_PAD)
            w13_done = True
        sess.step_once()
    P.finish_visit_tail(sess, v13, exp13, req_sb13, req_sf13, jp_cs12, jp_sf12, max_extra=45)
    records = P.commit_visit(hdr, records, 13, v13, sess, us_cs12, us_sf12, jp_cs12, jp_sf12, exp13, exp13_a, f"S1_rng_w{w13}", dialogs_delta=0)

    us_cs13, us_sf13, jp_cs13, jp_sf13 = sess.su.course_stars, sess.su.save_flags, sess.sj.course_stars, sess.sj.save_flags
    z_done = False
    while sess.u_idx < u14_t:
        if not z_done and z14 > 0 and sess.u_idx == 18328 and sess.sj.level == 6:
            for _ in range(z14):
                sess._step_jp(GamePad(0x2000, 0, 127))
            z_done = True
        sess.step_once()
    req_sb14 = C.target_star_bits(us_cs13, sess.su.course_stars)
    req_sf14 = C.target_sf_bits(us_sf13, sess.su.save_flags)
    P.finish_visit_tail(sess, v14, exp14, req_sb14, req_sf14, jp_cs13, jp_sf13, max_extra=45)
    P.commit_visit(hdr, records, 14, v14, sess, us_cs13, us_sf13, jp_cs13, jp_sf13, exp14, exp14_a, f"S1_lockstep_rng_{w12}_{w13}_{z14}", dialogs_delta=11)


if __name__ == "__main__":
    main()
