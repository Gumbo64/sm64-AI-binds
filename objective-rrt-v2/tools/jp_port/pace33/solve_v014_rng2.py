#!/usr/bin/env python3
"""4-thread guaranteed-unique-RNG finder for V014 WF 100c+S4 (generates 300+ distinct entry RNGs at <=22f cost!)."""
import multiprocessing as mp
import os
import random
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
    """Each job: (tag, cost, j_chunks_at_u14e, pb_at_u14e, rng_at_u14e)."""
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
        # Fast bailout at rel=200 (Thwomp/moving brick!) and rel=975 (top ledge!)
        failed_early = False
        while sess.u_idx < u14_t:
            sess.step_once()
            rel = sess.u_idx - u14_e
            if rel == 200 and sess.sj.pos_dist(sess.su) > 15.0:
                failed_early = True
                break
            if rel == 975 and sess.sj.pos_dist(sess.su) > 80.0:
                failed_early = True
                break
        if failed_early:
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
            "coins": sess.sj.coins, "rc": sess.sj.red_coins, "stars": sess.sj.stars,
            "end_d": round(sess.sj.pos_dist(sess.su), 2),
            "jp_len": len(sess.jp_pads), "passed": passed,
        })
    return out


def main():
    t0 = time.time()
    visits, next_lvl, next_area = P.load_route()
    v13, v14 = visits[13], visits[14]
    u13_e, u13_t = v13["entry_frame"], v13["exit_frame"] + 2
    u14_e, u14_t = v14["entry_frame"], v14["exit_frame"] + 2
    exp13, exp13_a = next_lvl.get(v13["exit_frame"]), next_area.get(v13["exit_frame"])
    exp14, exp14_a = next_lvl.get(v14["exit_frame"]), next_area.get(v14["exit_frame"])

    hdr, us_pads = C.load_m64(C.US_M64)
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)

    # Start from end of V012 so we can vary V013 (WF S3) + V014 Castle entry!
    g_us12, u12, g_jp12, jp12, _ = P.replay_to_visit_end(us_gen, jp_gen, us_pads, 12)
    su12, sj12 = C.FastState(g_us12, C.US), C.FastState(g_jp12, C.JP)
    us_cs12, us_sf12, jp_cs12, jp_sf12 = su12.course_stars, su12.save_flags, sj12.course_stars, sj12.save_flags

    # Walk to V013 WF spawn (first playable frame in WF!)
    sess0 = C.LockstepSession(g_us12, u12, g_jp12, us_pads, jp_pads_out=[], prev_jp_btn=jp12[-1].button, jp_gen=jp_gen)
    while sess0.u_idx < u13_e + 85 and not (sess0.sj.level == 24 and sess0.sj.action not in (0x1300, 0x1924, 0x1325)):
        sess0.step_once()
    u13_s = sess0.u_idx
    pre13_pads = list(sess0.jp_pads)
    uc13 = C.dump_mutable(us_gen, g_us12)
    jc13 = C.dump_mutable(jp_gen, g_jp12)
    pb13 = sess0.prev_jp_btn

    # Reference US states at u13_t and u14_e
    g_u = us_gen.create_game()
    C.restore_mutable(us_gen, g_u, uc13)
    su_ref = C.FastState(g_u, C.US)
    for k in range(u13_s, u13_t):
        g_u.step_game(us_pads[k])
    req_sb13 = C.target_star_bits(us_cs12, su_ref.course_stars)
    req_sf13 = C.target_sf_bits(us_sf12, su_ref.save_flags)
    us_cs13, us_sf13 = su_ref.course_stars, su_ref.save_flags
    for k in range(u13_t, u14_e):
        g_u.step_game(us_pads[k])
    uc14e = C.dump_mutable(us_gen, g_u)

    # Also get jp_cs13, jp_sf13 from existing v013.m64
    _, jp13_ref = C.load_m64(P.ckpt_path(13))
    g_jr = jp_gen.create_game()
    for p in jp13_ref:
        g_jr.step_game(p)
    sj_r = C.FastState(g_jr, C.JP)
    jp_cs13, jp_sf13 = sj_r.course_stars, sj_r.save_flags

    # Harvest 250+ UNIQUE V014 entry RNGs by varying:
    #   (a) dust actions at V013 WF spawn (w13=0..30 + optional 1-2f stick/Z/B dust tap at u13_s!)
    #   (b) V014 Castle entry crouch-slide / spin / wait (u=18318..18335)
    # Wait: first harvest unique V013 exit states (fast: ~250 frames each -> 100 in 2s!),
    # then for each unique V013 exit state, also try z14 in [0, 1, 2, 3, 4] at V014 Castle u=18328!
    v13_snaps = {}  # exit_rng -> (cost13, tag13, jc_at_u13t, pb_at_u13t, seg13_pads)
    cu_l, cj_l = us_gen.create_game(), jp_gen.create_game()

    # Try combinations at V013 spawn: (w_wait, dust_mode)
    # dust_mode 0 = pure neutral wait
    # dust_mode 1..6 = tiny 1-4f stick/Z/A/B tap BEFORE returning to spawn pos or immediately running
    v13_trials = []
    for w in range(0, 26):
        v13_trials.append((w, w, 0, ()))
    # Also try 1..5 frames of Z-crouch / B-punch / stick-tap at V013 spawn (changes dust RNG!)
    rng_py = random.Random(1400)
    for ti in range(180):
        w = rng_py.randint(0, 18)
        k = rng_py.randint(1, 5)
        seq = []
        for _ in range(k):
            seq.append((rng_py.choice([0, 0x2000, 0x4000]), rng_py.choice([-127, -60, 0, 60, 127]), rng_py.choice([-127, -60, 0, 60, 127])))
        v13_trials.append((w + k, w, ti + 1, tuple(seq)))
    v13_trials.sort(key=lambda x: x[0])

    for cost13, w, tid, dseq in v13_trials:
        if len(v13_snaps) >= 120:
            break
        C.restore_mutable(us_gen, cu_l, uc13)
        C.restore_mutable(jp_gen, cj_l, jc13)
        sess = C.LockstepSession(cu_l, u13_s, cj_l, us_pads, jp_pads_out=[], prev_jp_btn=pb13, jp_gen=jp_gen)
        for _ in range(w):
            sess._step_jp(C.NEUTRAL_PAD)
        for b, sx, sy in dseq:
            sess._step_jp(GamePad(b, sx, sy))
        if dseq:
            sess.pd_gain = (0.25, 1.2, 45.0)
        while sess.u_idx < u13_t:
            if sess.u_idx > u13_s + 60:
                sess.pd_gain = None
            sess.step_once()
        P.finish_visit_tail(sess, v13, exp13, req_sb13, req_sf13, jp_cs12, jp_sf12, max_extra=45)
        if sess.sj.stars != 15 or sess.sj.level != 6 or sess.sj.pos_dist(sess.su) > 6.0:
            continue
        r13 = sess.sj.rng
        real_cost13 = (len(pre13_pads) + len(sess.jp_pads)) - (u13_t - u12)
        if r13 not in v13_snaps or real_cost13 < v13_snaps[r13][0]:
            v13_snaps[r13] = (real_cost13, f"w{w}_t{tid}", C.dump_mutable(jp_gen, cj_l), sess.prev_jp_btn, pre13_pads + list(sess.jp_pads), C.dump_mutable(us_gen, cu_l))

    print(f"Harvested {len(v13_snaps)} unique V013 exit RNGs in {time.time()-t0:.1f}s!", flush=True)

    # Expand each unique V013 exit state through V014 Castle with z14 in [0, 1, 2, 3] -> unique V014 entry RNGs!
    seen_r14 = {}  # r14 -> (total_cost, tag, jc_u14e, pb_u14e, seg13, seg14_hub)
    for r13, (c13, tag13, jc13t, pb13t, seg13, uc13t) in sorted(v13_snaps.items(), key=lambda kv: kv[1][0]):
        for z14 in (0, 1, 2, 3, 4):
            C.restore_mutable(us_gen, cu_l, uc13t)
            C.restore_mutable(jp_gen, cj_l, jc13t)
            sess = C.LockstepSession(cu_l, u13_t, cj_l, us_pads, jp_pads_out=[], prev_jp_btn=pb13t, jp_gen=jp_gen)
            z_done = False
            while sess.u_idx < u14_e:
                if not z_done and z14 > 0 and sess.u_idx == 18328 and sess.sj.level == 6:
                    for _ in range(z14):
                        sess._step_jp(GamePad(0x2000, 0, 127))
                    z_done = True
                sess.step_once()
            if sess.sj.level != 24:
                continue
            r14 = sess.sj.rng
            tot_cost = c13 + (len(sess.jp_pads) - (u14_e - u13_t))
            if r14 not in seen_r14 or tot_cost < seen_r14[r14][0]:
                seen_r14[r14] = (tot_cost, f"{tag13}_z{z14}", C.dump_mutable(jp_gen, cj_l), sess.prev_jp_btn, seg13, list(sess.jp_pads))

    jobs = [
        (tag, cost, jc_e, pb_e, r14)
        for r14, (cost, tag, jc_e, pb_e, _, _) in sorted(seen_r14.items(), key=lambda kv: kv[1][0])
    ]
    print(f"Prepared {len(jobs)} UNIQUE V014 entry RNGs (cost {jobs[0][1]}..{jobs[-1][1]}f) in {time.time()-t0:.1f}s! Evaluating on 4 workers...", flush=True)

    ctx = {
        "v14": v14, "u14_e": u14_e, "u14_t": u14_t,
        "exp14": exp14, "exp14_a": exp14_a,
        "us_cs13": us_cs13, "us_sf13": us_sf13, "jp_cs13": jp_cs13, "jp_sf13": jp_sf13,
        "uc14e": uc14e,
    }
    us_tuples = C.pads_to_tuples(us_pads)
    winner = None
    best_c = None
    mp_ctx = mp.get_context("spawn")
    with mp_ctx.Pool(4, initializer=_init_worker, initargs=(C.US_ROM, C.JP_ROM, us_tuples, ctx)) as pool:
        for start in range(0, len(jobs), 48):
            wave = jobs[start:start + 48]
            chunks = [wave[i::4] for i in range(4)]
            for res in pool.map(_eval_v14_batch, chunks):
                for h in res:
                    print(
                        f"  [TOP LEDGE OK] tag={h['tag']:14s} cost={h['cost']:+3d}f rng={h['rng']:5d} "
                        f"c={h['coins']:3d}/100 rc={h['rc']}/8 st={h['stars']}/17 end_d={h['end_d']:.2f} PASS={h['passed']}",
                        flush=True,
                    )
                    if h["passed"]:
                        if winner is None or h["cost"] < winner["cost"]:
                            winner = h
                    if best_c is None or (h["coins"], -h["cost"]) > (best_c["coins"], -best_c["cost"]):
                        best_c = h
            if winner is not None:
                break

    print(f"Done in {time.time()-t0:.1f}s: winner={winner}, best_c={best_c}", flush=True)
    if winner is None:
        return

    # Commit V013 and V014!
    r14_w = winner["rng"]
    tot_cost, tag, jc_e, pb_e, seg13, seg14_hub = seen_r14[r14_w]

    g_us, u_idx, g_jp, jp_pads, _ = P.replay_to_visit_end(us_gen, jp_gen, us_pads, 12)
    full13 = list(jp_pads) + seg13
    for p in seg13:
        g_jp.step_game(p)
    while u_idx < u13_t:
        g_us.step_game(us_pads[u_idx])
        u_idx += 1
    sess13 = C.LockstepSession(g_us, u13_t, g_jp, us_pads, jp_pads_out=full13, prev_jp_btn=full13[-1].button, jp_gen=jp_gen)
    records = [r for r in P.load_progress()["visits"] if r["visit_idx"] < 13]
    records = P.commit_visit(hdr, records, 13, v13, sess13, us_cs12, us_sf12, jp_cs12, jp_sf12, exp13, exp13_a, f"S1_rng_{tag}", dialogs_delta=0)

    # Now run V014 cleanly from end of V013!
    us_cs13_live, us_sf13_live = sess13.su.course_stars, sess13.su.save_flags
    jp_cs13_live, jp_sf13_live = sess13.sj.course_stars, sess13.sj.save_flags
    for p in seg14_hub:
        sess13._step_jp(p)
    while sess13.u_idx < u14_e:
        sess13._step_us()
    while sess13.u_idx < u14_t:
        sess13.step_once()
    req_sb14 = C.target_star_bits(us_cs13_live, sess13.su.course_stars)
    req_sf14 = C.target_sf_bits(us_sf13_live, sess13.su.save_flags)
    P.finish_visit_tail(sess13, v14, exp14, req_sb14, req_sf14, jp_cs13_live, jp_sf13_live, max_extra=45)
    P.commit_visit(hdr, records, 14, v14, sess13, us_cs13_live, us_sf13_live, jp_cs13_live, jp_sf13_live, exp14, exp14_a, f"S1_lockstep_rng_{tag}", dialogs_delta=11)


if __name__ == "__main__":
    main()
