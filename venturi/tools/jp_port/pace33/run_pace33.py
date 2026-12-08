#!/usr/bin/env python3
"""Pace-strict continuous Milestone 1 builder (V000..V028, 33 stars, cum_delta <= 0)."""
import argparse
import json
import os
import random
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as P
import jp_core as C
from splicer import SplicerPool, run_lockstep_eval
import chain_builder as CB
from sm64_binds import SM64GameGenerator, GamePad


def try_hub_rng_nudges(
    pool, us_gen, jp_gen, cu, cj,
    pre_uc, pre_jc, pre_ui, pre_pb,
    u_target, us_pads, visit, exp_next, exp_next_area,
    us_cs0, us_sf0, jp_cs0, jp_sf0,
    n_nudges=120, max_wait=8, seed=101,
):
    """Test 0-frame hub stick/camera nudges + 1..max_wait hub waits to roll favorable RNG at course entry."""
    u_entry = visit["entry_frame"]
    hub_len = u_entry - pre_ui
    cands = []
    for w in range(1, max_wait + 1):
        cands.append({"id": f"wait_{w}", "mode": "wait", "wait": w})
    if hub_len >= 12:
        rng = random.Random(seed)
        base_hub = C.pads_to_tuples(us_pads[pre_ui:u_entry])
        for i in range(n_nudges):
            seq = list(base_hub)
            # Apply 1-3 tiny stick or C-button nudges early/mid hub walk (before warp/door!)
            nf = rng.choice([1, 1, 2, 3])
            for _ in range(nf):
                pos = rng.randint(1, max(1, hub_len - 10))
                b0, sx0, sy0 = seq[pos]
                kind = rng.choice(["sx", "sy", "both", "cam"])
                if kind == "sx":
                    ds = rng.choice([-12, -8, -5, -3, 3, 5, 8, 12])
                    seq[pos] = (b0, max(-127, min(127, sx0 + ds)), sy0)
                elif kind == "sy":
                    ds = rng.choice([-12, -8, -5, -3, 3, 5, 8, 12])
                    seq[pos] = (b0, sx0, max(-127, min(127, sy0 + ds)))
                elif kind == "both":
                    dx, dy = rng.randint(-10, 10), rng.randint(-10, 10)
                    seq[pos] = (b0, max(-127, min(127, sx0 + dx)), max(-127, min(127, sy0 + dy)))
                else:
                    tb = rng.choice([C.L_CBUTTONS, C.R_CBUTTONS, C.U_CBUTTONS, C.D_CBUTTONS])
                    seq[pos] = (b0 ^ tb, sx0, sy0)
            cands.append({
                "id": f"hubrng_{i}",
                "mode": "replace",
                "u_skip": hub_len,
                "jp_prefix": seq,
                "pd_gain": (0.25, 1.2, 40.0) if (i % 3 == 0) else None,
            })

    batches = pool._split_batches(cands)
    jobs = [{
        "u_chunks": pre_uc, "j_chunks": pre_jc,
        "u_idx0": pre_ui, "u_target": u_target,
        "visit": visit, "exp_next": exp_next, "exp_next_area": exp_next_area,
        "us_cs0": us_cs0, "us_sf0": us_sf0,
        "jp_cs0": jp_cs0, "jp_sf0": jp_sf0,
        "prev_btn0": pre_pb, "max_hub_dist": None,
        "candidates": b,
    } for b in batches]

    from splicer import _worker_batch_prefix_trials
    best_pass = None
    for res in pool.pool.map(_worker_batch_prefix_trials, jobs):
        bp = res["best_pass"]
        if bp is not None:
            if best_pass is None or bp["score_key"] < best_pass["score_key"]:
                best_pass = bp
    return best_pass


def solve_visit_tight(
    pool, us_gen, jp_gen, cu, cj, sess, visit, exp_next, exp_next_area,
    us_pads, max_play_delta=25,
):
    vi = visit["visit_idx"]
    u_entry = visit["entry_frame"]
    u_target = min(len(us_pads), visit["exit_frame"] + 2)
    txt_exp = P.EXPECTED_TXT_DELTA.get(vi, 0)

    # Snapshot pre-hub (right at end of previous visit)
    pre_uc = C.dump_mutable(us_gen, sess.g_us)
    pre_jc = C.dump_mutable(jp_gen, sess.g_jp)
    pre_ui = sess.u_idx
    pre_jlen = len(sess.jp_pads)
    pre_pb = sess.prev_jp_btn
    us_cs0, us_sf0 = sess.su.course_stars, sess.su.save_flags
    jp_cs0, jp_sf0 = sess.sj.course_stars, sess.sj.save_flags
    us_total_seg = u_target - pre_ui

    # Walk hub normally to entry
    ok_ent = P.walk_hub_to_entry(sess, u_entry, visit)
    ent_uc = C.dump_mutable(us_gen, sess.g_us)
    ent_jc = C.dump_mutable(jp_gen, sess.g_jp)
    ent_ui = sess.u_idx
    ent_jlen = len(sess.jp_pads)
    ent_pb = sess.prev_jp_btn
    hub_jp = C.pads_to_tuples(sess.jp_pads[pre_jlen:])

    # 1. Pure S1 Lockstep
    s1 = run_lockstep_eval(
        us_gen, jp_gen, cu, cj, ent_uc, ent_jc, ent_ui, u_target,
        us_pads, visit, exp_next, us_cs0, us_sf0, jp_cs0, jp_sf0,
        prev_btn0=ent_pb, exp_next_area=exp_next_area,
    )
    if s1["passed"]:
        tot_jp = len(hub_jp) + s1["jp_len"]
        play_d = (tot_jp - us_total_seg) - txt_exp
        if play_d <= max_play_delta:
            return True, hub_jp + s1["jp_tuples"], "S1_lockstep", sum(d["delta"] for d in s1["dialogs_synced"])

    # 2. S1B PD Lockstep
    best_pd = None
    for pd_g in ((0.15, 0.8, 30.0), (0.25, 1.2, 45.0), (0.40, 1.8, 65.0)):
        ev = run_lockstep_eval(
            us_gen, jp_gen, cu, cj, ent_uc, ent_jc, ent_ui, u_target,
            us_pads, visit, exp_next, us_cs0, us_sf0, jp_cs0, jp_sf0,
            prev_btn0=ent_pb, pd_gain=pd_g, exp_next_area=exp_next_area,
        )
        if ev["passed"]:
            tot_jp = len(hub_jp) + ev["jp_len"]
            play_d = (tot_jp - us_total_seg) - txt_exp
            if best_pd is None or tot_jp < best_pd[0]:
                best_pd = (tot_jp, play_d, hub_jp + ev["jp_tuples"], f"S1B_pd_{pd_g[0]}", sum(d["delta"] for d in ev["dialogs_synced"]))
    if best_pd is not None and best_pd[1] <= max_play_delta:
        return True, best_pd[2], best_pd[3], best_pd[4]

    # 3. S2 Hub 0-frame RNG nudges + small waits (0..8f)
    print(f"  [V{vi:03d} {visit['level_name']}] S1/S1B miss (s1 st={s1['jp_stars']}/{s1['us_stars']} c={s1['jp_coins']}/{s1['us_coins']} fd={s1['first_any_diff'] or s1['first_pos_diff']}). Trying S2 hub-RNG...", flush=True)
    bp = try_hub_rng_nudges(
        pool, us_gen, jp_gen, cu, cj,
        pre_uc, pre_jc, pre_ui, pre_pb,
        u_target, us_pads, visit, exp_next, exp_next_area,
        us_cs0, us_sf0, jp_cs0, jp_sf0,
        n_nudges=140, max_wait=10, seed=vi * 313 + 7,
    )
    if bp is not None:
        play_d = (bp["jp_len"] - us_total_seg) - txt_exp
        print(f"  [V{vi:03d} S2 HUB-RNG WIN] cand={bp['cand_id']} jp_len={bp['jp_len']} vs us={us_total_seg} play_d={play_d:+d}f", flush=True)
        if play_d <= max_play_delta:
            return True, bp["jp_tuples"], f"S2_{bp['cand_id']}", None

    # 4. S3 Tight Local Splice around first_any_diff (1-3 hops, tight time)
    fd = s1["first_any_diff"] or s1["first_pos_diff"]
    if fd is not None:
        d_u = fd["us_frame"]
        # Check if right after a dialog -> start right after dialog ends!
        after_dlg = False
        for dlg in visit.get("dialogs", []):
            if dlg["end_frame"] - 10 <= d_u <= dlg["end_frame"] + 35:
                after_dlg = True
                break
        cfgs = (
            [(max(ent_ui, d_u - 2), 24), (max(ent_ui, d_u - 2), 40), (max(ent_ui, d_u - 2), 64)]
            if after_dlg else
            [(max(ent_ui, d_u - 16), 28), (max(ent_ui, d_u - 18), 52), (max(ent_ui, d_u - 30), 64)]
        )
        for ts, W in cfgs:
            if ts >= u_target - 8:
                continue
            u_sc, j_sc, u_si, j_mid, pb_si = CB.replay_prefix_and_snapshot(
                us_gen, jp_gen, cu, cj, ent_uc, ent_jc, ent_ui, None, ts, us_pads, ent_pb
            )
            hres = pool.run_strategy3_hop(
                us_gen, jp_gen, cu, cj, u_sc, j_sc, u_si, u_target, us_pads, visit, exp_next,
                us_cs0, us_sf0, jp_cs0, jp_sf0, pb_si,
                window_len=W, pop_size=64, generations=16, seed=vi * 97 + W, time_budget=6.0,
                exp_next_area=exp_next_area,
            )
            if hres["passed"]:
                full_jp = hub_jp + j_mid + hres["jp_tuples"]
                play_d = (len(full_jp) - us_total_seg) - txt_exp
                print(f"  [V{vi:03d} S3 WIN] {hres['method']} jp_len={len(full_jp)} vs us={us_total_seg} play_d={play_d:+d}f", flush=True)
                if play_d <= max_play_delta:
                    return True, full_jp, f"S3_{hres['method']}", None

    if best_pd is not None:
        print(f"  [V{vi:03d}] Best S1B exceeded max_play_delta ({best_pd[1]:+d}f > {max_play_delta}f)", flush=True)
    return False, None, "needs_custom_tight_solve", None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--start", type=int, default=3)
    parser.add_argument("--end", type=int, default=28)
    parser.add_argument("--max-play-delta", type=int, default=25)
    args = parser.parse_args()

    hdr, us_pads = C.load_m64(C.US_M64)
    visits, next_lvl, next_area = P.load_route()
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    cu = us_gen.create_game()
    cj = jp_gen.create_game()

    g_us, u_idx, g_jp, jp_pads, rec_prev = P.replay_to_visit_end(us_gen, jp_gen, us_pads, args.start - 1)
    records = [r for r in P.load_progress()["visits"] if r["visit_idx"] < args.start]
    print(f"Resumed from V{args.start-1:03d}: JP={len(jp_pads)} US={u_idx} cum={len(jp_pads)-u_idx:+d}f stars={rec_prev['stars']}", flush=True)

    sess = C.LockstepSession(g_us, u_idx, g_jp, us_pads, jp_pads_out=list(jp_pads), prev_jp_btn=jp_pads[-1].button, jp_gen=jp_gen)
    pool = SplicerPool(workers=4)
    try:
        for vi in range(args.start, args.end + 1):
            v = visits[vi]
            exp_next = next_lvl.get(v["exit_frame"])
            exp_next_area = next_area.get(v["exit_frame"])
            u_target = min(len(us_pads), v["exit_frame"] + 2)

            pre_uc = C.dump_mutable(us_gen, sess.g_us)
            pre_jc = C.dump_mutable(jp_gen, sess.g_jp)
            pre_ui = sess.u_idx
            pre_jlen = len(sess.jp_pads)
            pre_pb = sess.prev_jp_btn
            us_cs0, us_sf0 = sess.su.course_stars, sess.su.save_flags
            jp_cs0, jp_sf0 = sess.sj.course_stars, sess.sj.save_flags

            ok, seg_tuples, method, txt_d = solve_visit_tight(
                pool, us_gen, jp_gen, cu, cj, sess, v, exp_next, exp_next_area,
                us_pads, max_play_delta=args.max_play_delta,
            )
            if not ok:
                print(f"STOPPED AT V{vi:03d} {v['level_name']} ({method})! Needs surgical tight solve.", flush=True)
                break

            # Apply seg_tuples cleanly onto pre-hub state!
            C.restore_mutable(us_gen, sess.g_us, pre_uc)
            C.restore_mutable(jp_gen, sess.g_jp, pre_jc)
            sess.su.refresh_base()
            sess.sj.refresh_base()
            del sess.jp_pads[pre_jlen:]
            sess.u_idx = pre_ui
            sess.prev_jp_btn = pre_pb
            for b, sx, sy in seg_tuples:
                sess._step_jp(GamePad(b, sx, sy))
            while sess.u_idx < u_target:
                sess._step_us()

            records = P.commit_visit(
                hdr, records, vi, v, sess,
                us_cs0, us_sf0, jp_cs0, jp_sf0,
                exp_next, exp_next_area, method, dialogs_delta=txt_d,
            )
    finally:
        pool.close()


if __name__ == "__main__":
    main()
