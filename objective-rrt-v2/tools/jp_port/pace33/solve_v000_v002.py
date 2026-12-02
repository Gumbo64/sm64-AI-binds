#!/usr/bin/env python3
"""Seed V000-V001 and solve V002 CCM 100c+S3 with 0-frame RNG manipulation on 14 cores."""
import concurrent.futures
import math
import os
import random
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as P
from sm64_binds import SM64GameGenerator, GamePad
import jp_core as C

_W_US_GEN = None
_W_JP_GEN = None
_W_US_PADS = None
_W_CU = None
_W_CJ = None


def _init_worker():
    global _W_US_GEN, _W_JP_GEN, _W_US_PADS, _W_CU, _W_CJ
    _, _W_US_PADS = C.load_m64(C.US_M64)
    _W_US_GEN = SM64GameGenerator.from_file(C.US_ROM)
    _W_JP_GEN = SM64GameGenerator.from_file(C.JP_ROM)
    _W_CU = _W_US_GEN.create_game()
    _W_CJ = _W_JP_GEN.create_game()


def _eval_v002_batch(job):
    """Evaluate a batch of 0-frame perturbations from pre-hub (end of V001) or V002 entry."""
    u_chunks = job["u_chunks"]
    j_chunks = job["j_chunks"]
    u_idx0 = job["u_idx0"]
    u_entry = job["u_entry"]
    u_target = job["u_target"]
    visit = job["visit"]
    exp_next = job["exp_next"]
    us_cs0 = job["us_cs0"]
    us_sf0 = job["us_sf0"]
    jp_cs0 = job["jp_cs0"]
    jp_sf0 = job["jp_sf0"]
    prev_btn0 = job["prev_btn0"]
    req_sb = job["req_sb"]
    req_sf = job["req_sf"]

    best_pass = None
    best_diag = None

    for cand in job["candidates"]:
        C.restore_mutable(_W_US_GEN, _W_CU, u_chunks)
        C.restore_mutable(_W_JP_GEN, _W_CJ, j_chunks)
        # Apply perturbations during Lockstep!
        # cand: {'id': str, 'edits': {u_frame: (db, dsx, dsy)}, 'wait': int}
        edits = cand.get("edits", {})
        wait = cand.get("wait", 0)
        pd_after = cand.get("pd_after")  # optional (rel_start, rel_end, (kp, kd, cap))

        jp_out = []
        prev_btn = prev_btn0
        for _ in range(wait):
            _W_CJ.step_game(C.NEUTRAL_PAD)
            jp_out.append(C.NEUTRAL_PAD)
            prev_btn = 0

        sess = C.LockstepSession(_W_CU, u_idx0, _W_CJ, _W_US_PADS, jp_pads_out=jp_out, prev_jp_btn=prev_btn, jp_gen=_W_JP_GEN)
        su, sj = sess.su, sess.sj

        # Step up to u_entry + 520 first (fast filter past rel=463 penguin & chimney!)
        u_check = u_entry + 520
        entered = False
        rng_at_entry = None
        d463 = 9999.0
        d500 = 9999.0
        area520 = -1

        while sess.u_idx < u_check:
            u_now = sess.u_idx
            if u_now in edits:
                db, dsx, dsy = edits[u_now]
                # Temporarily override pad for JP only
                pad = _W_US_PADS[u_now]
                sess._step_us()
                nb = (pad.button ^ db) & 0xFFFF
                nsx = max(-127, min(127, pad.stick_x + dsx))
                nsy = max(-127, min(127, pad.stick_y + dsy))
                sess._step_jp(GamePad(nb, nsx, nsy))
            else:
                if pd_after is not None:
                    rel = u_now - u_entry
                    sess.pd_gain = pd_after[2] if (pd_after[0] <= rel <= pd_after[1]) else None
                sess.step_once()

            if not entered and sess.u_idx >= u_entry:
                entered = (sj.level == visit["level"])
                rng_at_entry = sj.rng
                if not entered:
                    break
            rel = sess.u_idx - u_entry
            if rel == 120 and sj.act != visit["act"]:
                entered = False
                break
            if rel == 463:
                d463 = su.pos_dist(sj) if (su.level == sj.level and su.area == sj.area) else 9999.0
            elif rel == 470:
                d470 = su.pos_dist(sj) if (su.level == sj.level and su.area == sj.area) else 9999.0
                d463 = max(d463, d470)
            elif rel == 500:
                d500 = su.pos_dist(sj) if (su.level == sj.level and su.area == sj.area) else 9999.0

        if not entered:
            continue

        area520 = sj.area
        d520 = su.pos_dist(sj) if (su.level == sj.level and su.area == sj.area) else 9999.0
        diag_key = (0 if area520 == su.area else 1, d463, d520)
        if best_diag is None or diag_key < best_diag["key"]:
            best_diag = {
                "key": diag_key,
                "id": cand["id"],
                "rng": rng_at_entry,
                "d463": round(d463, 2),
                "d500": round(d500, 2),
                "d520": round(d520, 2),
                "area520": area520,
                "us_area520": su.area,
            }

        # Only continue full rollout if we made it into Area 2 (same area as US) with decent alignment!
        if area520 == su.area and d520 < 250.0:
            sess.pd_gain = None
            while sess.u_idx < u_target:
                sess.step_once()
            P.finish_visit_tail(sess, visit, exp_next, req_sb, req_sf, jp_cs0, jp_sf0, max_extra=50)
            passed = C.check_visit_passed(visit, su, sj, us_cs0, us_sf0, jp_cs0, jp_sf0, expected_next_level=exp_next)
            end_dist = su.pos_dist(sj) if su.level == sj.level else 99999.0
            if passed:
                score = (len(sess.jp_pads), end_dist)
                if best_pass is None or score < best_pass["score"]:
                    best_pass = {
                        "score": score,
                        "id": cand["id"],
                        "jp_len": len(sess.jp_pads),
                        "end_dist": round(end_dist, 2),
                        "d463": round(d463, 2),
                        "d520": round(d520, 2),
                        "rng": rng_at_entry,
                        "dialogs": sess.dialogs_synced,
                        "jp_tuples": C.pads_to_tuples(sess.jp_pads),
                    }
            else:
                # Track how close full run got!
                stars_got = bin(int.from_bytes(C.target_star_bits(jp_cs0, sj.course_stars), "little")).count("1")
                if best_diag["key"][0] == 0:
                    best_diag["full_stars"] = stars_got
                    best_diag["full_coins"] = sj.coins
                    best_diag["full_dist"] = round(end_dist, 1)

    return {"best_pass": best_pass, "best_diag": best_diag}


def main():
    hdr, us_pads = C.load_m64(C.US_M64)
    visits, next_lvl, next_area = P.load_route()

    print("Loading US & JP engines...", flush=True)
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)

    # 1. Seed V000 and V001 cleanly from Frame 0!
    g_us, u_idx, g_jp, jp_pads = C.boot_us_and_jp(us_gen, jp_gen, us_pads)
    print(f"Boot: JP={len(jp_pads)}f US={u_idx}f (delta={len(jp_pads)-u_idx:+d}f)", flush=True)
    sess = C.LockstepSession(g_us, u_idx, g_jp, us_pads, jp_pads_out=jp_pads, prev_jp_btn=jp_pads[-1].button, jp_gen=jp_gen)

    records = []
    for vi in (0, 1):
        v = visits[vi]
        exp_next = next_lvl.get(v["exit_frame"])
        exp_next_area = next_area.get(v["exit_frame"])
        P.walk_hub_to_entry(sess, v["entry_frame"], v)
        us_cs0, us_sf0 = sess.su.course_stars, sess.su.save_flags
        jp_cs0, jp_sf0 = sess.sj.course_stars, sess.sj.save_flags
        u_target = v["exit_frame"] + 2
        sess.dialogs_synced.clear()
        while sess.u_idx < u_target:
            sess.step_once()
        txt_d = sum(d["delta"] for d in sess.dialogs_synced)
        records = P.commit_visit(hdr, records, vi, v, sess, us_cs0, us_sf0, jp_cs0, jp_sf0, exp_next, exp_next_area, "S1_lockstep", dialogs_delta=txt_d)

    # Now we are at end of V001 (us=4237, jp=4172, cum=-65f)!
    # Snapshot pre-hub V001->V002!
    v2 = visits[2]
    exp_next = next_lvl.get(v2["exit_frame"])
    exp_next_area = next_area.get(v2["exit_frame"])
    u_entry = v2["entry_frame"]  # 4488
    u_target = v2["exit_frame"] + 2  # 6799

    pre_u_chunks = C.dump_mutable(us_gen, sess.g_us)
    pre_j_chunks = C.dump_mutable(jp_gen, sess.g_jp)
    pre_u_idx = sess.u_idx  # 4237
    pre_j_len = len(sess.jp_pads)  # 4172
    pre_prev_btn = sess.prev_jp_btn
    us_cs0, us_sf0 = sess.su.course_stars, sess.su.save_flags
    jp_cs0, jp_sf0 = sess.sj.course_stars, sess.sj.save_flags

    # Also walk hub cleanly to snapshot V002 entry and get targets
    P.walk_hub_to_entry(sess, u_entry, v2)
    u_entry_chunks = C.dump_mutable(us_gen, sess.g_us)
    j_entry_chunks = C.dump_mutable(jp_gen, sess.g_jp)
    j_entry_len = len(sess.jp_pads)
    prev_btn_entry = sess.prev_jp_btn
    print(f"V002 Entry: JP={j_entry_len}f US={sess.u_idx}f (delta={j_entry_len-sess.u_idx:+d}f) JP_RNG={hex(sess.sj.rng)} US_RNG={hex(sess.su.rng)}", flush=True)

    cu_tmp = us_gen.create_game()
    req_sb, req_sf, _, _, _ = P.get_visit_targets(us_gen, cu_tmp, u_entry_chunks, u_entry, u_target, us_pads, us_cs0, us_sf0)

    # First, generate 500 0-frame perturbations:
    # Group A: 0-frame nudges during V001->V002 hub walk (u in 4240..4440) -> changes RNG at CCM entry with 0 drift inside CCM!
    # Group B: 1..12 frame waits in Castle hub (just in case!)
    # Group C: 0-frame tiny 1-2 frame nudges inside V002 (rel in 20..445)
    cands_hub = []
    # Baseline
    cands_hub.append({"id": "base", "edits": {}, "wait": 0})
    # Small hub waits 1..15
    for w in range(1, 16):
        cands_hub.append({"id": f"hub_wait_{w}", "edits": {}, "wait": w})
    # 0-frame stick/camera nudges during hub walk (u = 4240..4430)
    rng = random.Random(2026)
    for i in range(420):
        nf = rng.choice([1, 1, 2, 3])
        edits = {}
        for _ in range(nf):
            uf = rng.randint(4242, 4425)
            kind = rng.choice(["sx", "sy", "both", "cam"])
            if kind == "sx":
                edits[uf] = (0, rng.choice([-12, -8, -5, -3, -1, 1, 3, 5, 8, 12]), 0)
            elif kind == "sy":
                edits[uf] = (0, 0, rng.choice([-12, -8, -5, -3, -1, 1, 3, 5, 8, 12]))
            elif kind == "both":
                edits[uf] = (0, rng.randint(-10, 10), rng.randint(-10, 10))
            else:
                edits[uf] = (rng.choice([C.L_CBUTTONS, C.R_CBUTTONS, C.U_CBUTTONS, C.D_CBUTTONS]), 0, 0)
        cands_hub.append({"id": f"hub_nudge_{i}", "edits": edits, "wait": 0})

    # Also test inside V002 (rel 10..445) with tiny nudges
    for i in range(280):
        uf = u_entry + rng.randint(10, 440)
        dsx = rng.choice([-6, -4, -2, -1, 1, 2, 4, 6])
        dsy = rng.choice([-6, -4, -2, -1, 1, 2, 4, 6])
        edits = {uf: (0, dsx, dsy)}
        if i % 2 == 0:
            # Paired opposite nudge next frame to keep pos nearly identical!
            edits[uf + 1] = (0, -dsx, -dsy)
        cands_hub.append({"id": f"v2_nudge_{i}", "edits": edits, "wait": 0})

    print(f"Testing {len(cands_hub)} candidates on 14 cores...", flush=True)
    t0 = time.time()
    workers = 14
    chunks = [cands_hub[i::workers] for i in range(workers)]
    jobs = []
    for ch in chunks:
        if not ch:
            continue
        jobs.append({
            "u_chunks": pre_u_chunks,
            "j_chunks": pre_j_chunks,
            "u_idx0": pre_u_idx,
            "u_entry": u_entry,
            "u_target": u_target,
            "visit": v2,
            "exp_next": exp_next,
            "us_cs0": us_cs0,
            "us_sf0": us_sf0,
            "jp_cs0": jp_cs0,
            "jp_sf0": jp_sf0,
            "prev_btn0": pre_prev_btn,
            "req_sb": req_sb,
            "req_sf": req_sf,
            "candidates": ch,
        })

    best_pass = None
    best_diag = None
    with concurrent.futures.ProcessPoolExecutor(max_workers=workers, initializer=_init_worker) as ex:
        for res in ex.map(_eval_v002_batch, jobs):
            bp = res["best_pass"]
            bd = res["best_diag"]
            if bp is not None and (best_pass is None or bp["score"] < best_pass["score"]):
                best_pass = bp
            if bd is not None and (best_diag is None or bd["key"] < best_diag["key"]):
                best_diag = bd

    elapsed = time.time() - t0
    print(f"Done in {elapsed:.1f}s! best_diag={best_diag}", flush=True)
    if best_pass is not None:
        v_delta = (pre_j_len + best_pass["jp_len"]) - u_target - (-65)
        print(
            f"*** V002 SOLVED! id={best_pass['id']} jp_len={best_pass['jp_len']} "
            f"visit_delta={v_delta:+d}f d463={best_pass['d463']} d520={best_pass['d520']} "
            f"end_dist={best_pass['end_dist']} dlgs={best_pass['dialogs']} ***",
            flush=True,
        )
        # Apply onto live sess and commit!
        del sess.jp_pads[pre_j_len:]
        C.restore_mutable(jp_gen, sess.g_jp, pre_j_chunks)
        sess.sj.refresh_base()
        sess.prev_jp_btn = pre_prev_btn
        for (b, sx, sy) in best_pass["jp_tuples"]:
            sess._step_jp(GamePad(b, sx, sy))
        C.restore_mutable(us_gen, sess.g_us, pre_u_chunks)
        sess.su.refresh_base()
        sess.u_idx = pre_u_idx
        while sess.u_idx < u_target:
            sess._step_us()
        txt_d = sum(d["delta"] for d in best_pass["dialogs"])
        P.commit_visit(hdr, records, 2, v2, sess, us_cs0, us_sf0, jp_cs0, jp_sf0, exp_next, exp_next_area, f"rng0_{best_pass['id']}", dialogs_delta=txt_d)
    else:
        print("No full pass yet in first batch.", flush=True)


if __name__ == "__main__":
    main()
