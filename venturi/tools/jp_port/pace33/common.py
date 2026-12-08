#!/usr/bin/env python3
"""Shared helpers for Milestone 1 pace33 continuous JP 33-star builder."""
import json
import math
import os
import sys
import time

JP_PORT_DIR = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port"
if JP_PORT_DIR not in sys.path:
    sys.path.insert(0, JP_PORT_DIR)

from sm64_binds import SM64GameGenerator, GamePad
import jp_core as C

PACE33_DIR = os.path.join(JP_PORT_DIR, "pace33")
PROGRESS_PATH = os.path.join(PACE33_DIR, "progress.json")
STAGE12_M64 = os.path.join(JP_PORT_DIR, "7310M-120star-jp-stage12.m64")

# Known natural JP textbox deltas per visit in V000..V028 (for reporting)
EXPECTED_TXT_DELTA = {
    0: +2,    # D129
    2: +11,   # D13
    5: +33,   # D110 +22, D111 +11
    8: +2,    # D14
    9: -5,    # D131
    11: +10,  # D30 -5, D114 +15
    14: +11,  # D13
    17: +4,   # D0
    18: -23,  # D17
    19: +10,  # D5 -1, D13 +11
    23: -18,  # 2x D107
    27: +11,  # D13
}


def load_route():
    route = json.load(open(C.ROUTE_JSON))
    visits = route["visits"]
    raw_segs = route["raw_level_segments"]
    next_lvl = {raw_segs[i]["exit_frame"]: raw_segs[i + 1]["level"] for i in range(len(raw_segs) - 1)}
    next_area = {raw_segs[i]["exit_frame"]: raw_segs[i + 1]["entry_area"] for i in range(len(raw_segs) - 1)}
    return visits, next_lvl, next_area


def load_progress():
    if os.path.exists(PROGRESS_PATH):
        return json.load(open(PROGRESS_PATH))
    return {"visits_done": 0, "visits": []}


def save_progress(records):
    os.makedirs(PACE33_DIR, exist_ok=True)
    last = records[-1] if records else None
    payload = {
        "visits_done": len(records),
        "target_visits": 29,
        "stars_done": last["stars"] if last else 0,
        "jp_total_frames": last["jp_frame"] if last else 1579,
        "us_total_frames": last["us_frame"] if last else 1646,
        "cum_delta": last["cum_delta"] if last else -67,
        "visits": records,
    }
    with open(PROGRESS_PATH, "w") as fp:
        json.dump(payload, fp, indent=2)


def ckpt_path(vi):
    return os.path.join(PACE33_DIR, f"v{vi:03d}.m64")


def replay_to_visit_end(us_gen, jp_gen, us_pads, vi):
    """Replay from Frame 0 up to end of visit `vi` using pace33/v{vi:03d}.m64."""
    prog = load_progress()
    rec = None
    for r in prog["visits"]:
        if r["visit_idx"] == vi:
            rec = r
            break
    assert rec is not None, f"Visit V{vi:03d} not found in progress.json"
    _, jp_pads = C.load_m64(ckpt_path(vi))
    g_jp = jp_gen.create_game()
    for p in jp_pads:
        g_jp.step_game(p)
    g_us = us_gen.create_game()
    u_idx = rec["us_frame"]
    for f in range(u_idx):
        g_us.step_game(us_pads[f])
    sj = C.FastState(g_jp, C.JP)
    su = C.FastState(g_us, C.US)
    assert sj.stars == rec["stars"], f"V{vi:03d} star mismatch {sj.stars} != {rec['stars']}"
    assert len(jp_pads) == rec["jp_frame"], f"V{vi:03d} frame mismatch {len(jp_pads)} != {rec['jp_frame']}"
    return g_us, u_idx, g_jp, jp_pads, rec


def walk_hub_to_entry(sess, u_entry, visit):
    """Walk hub transition via LockstepSession up to visit['entry_frame'], returning hub_cps."""
    hub_cps = {}
    us_pads = sess.us_pads
    while sess.u_idx < u_entry:
        sess.step_once()
    if sess.sj.level != visit["level"] or (sess.su.act != 0 and sess.sj.act != sess.su.act):
        for _ in range(25):
            if sess.sj.level == visit["level"] and (sess.su.act == 0 or sess.sj.act == sess.su.act):
                break
            p = (
                C.save_menu_mash_pad(sess.sj, sess.prev_jp_btn)
                if (sess.sj.act_select or sess.sj.in_save_menu() or sess.sj.in_blocking_dialog())
                else C.NEUTRAL_PAD
            )
            sess._step_jp(p)
    return sess.sj.level == visit["level"] and (sess.su.act == 0 or sess.sj.act == sess.su.act)


def finish_visit_tail(sess, visit, exp_next, req_sb, req_sf, jp_cs0, jp_sf0, max_extra=50):
    sj = sess.sj
    if exp_next is not None and sj.level != exp_next:
        got_goal = (
            C.target_star_bits(jp_cs0, sj.course_stars) == req_sb
            and C.target_sf_bits(jp_sf0, sj.save_flags) == req_sf
        )
        if got_goal or sj.in_save_menu() or sj.in_blocking_dialog() or sj.busy():
            for _ in range(max_extra):
                p = C.save_menu_mash_pad(sj, sess.prev_jp_btn)
                sess._step_jp(p)
                if sj.level == exp_next and not sj.busy():
                    break


def get_visit_targets(us_gen, cu, u_entry_chunks, u_idx0, u_target, us_pads, us_cs0, us_sf0):
    C.restore_mutable(us_gen, cu, u_entry_chunks)
    su = C.FastState(cu, C.US)
    for k in range(u_idx0, u_target):
        cu.step_game(us_pads[k])
    req_sb = C.target_star_bits(us_cs0, su.course_stars)
    req_sf = C.target_sf_bits(us_sf0, su.save_flags)
    return req_sb, req_sf, su.pos, su.level, su.area


def commit_visit(hdr, records, vi, visit, sess, us_cs0, us_sf0, jp_cs0, jp_sf0, exp_next, exp_next_area, method, dialogs_delta=None):
    assert C.check_visit_passed(visit, sess.su, sess.sj, us_cs0, us_sf0, jp_cs0, jp_sf0, expected_next_level=exp_next), \
        f"Commit verify FAILED on V{vi:03d}: lvl={sess.sj.level}/{exp_next} stars={sess.sj.stars}/{sess.su.stars}"
    if exp_next_area is not None and exp_next is not None and sess.sj.level == exp_next:
        assert sess.sj.area == exp_next_area, f"Area mismatch on V{vi:03d}: {sess.sj.area} != {exp_next_area}"

    jp_frame = len(sess.jp_pads)
    us_frame = sess.u_idx
    cum_delta = jp_frame - us_frame
    # Trim any existing records >= vi
    records = [r for r in records if r["visit_idx"] < vi]
    prev_cum = records[-1]["cum_delta"] if records else -67
    visit_delta = cum_delta - prev_cum
    txt_delta = dialogs_delta if dialogs_delta is not None else EXPECTED_TXT_DELTA.get(vi, 0)
    play_delta = visit_delta - txt_delta
    end_dist = round(sess.su.pos_dist(sess.sj), 2) if sess.su.level == sess.sj.level else 99999.0

    rec = {
        "visit_idx": vi,
        "level": visit["level"],
        "level_name": visit["level_name"],
        "act": visit["act"],
        "stars_collected": [f"{s['course_name']}:{s['star_label']}" for s in visit["stars_collected"]],
        "jp_frame": jp_frame,
        "us_frame": us_frame,
        "cum_delta": cum_delta,
        "visit_delta": visit_delta,
        "txt_delta": txt_delta,
        "play_delta": play_delta,
        "stars": sess.sj.stars,
        "save_flags": hex(sess.sj.save_flags),
        "method": method,
        "end_dist": end_dist,
    }
    records.append(rec)
    C.save_m64(ckpt_path(vi), hdr, sess.jp_pads)
    save_progress(records)
    print(
        f"[COMMIT V{vi:03d}] {visit['level_name']:6s} {str(rec['stars_collected']):26s} | "
        f"{rec['stars']:2d}* | JP={jp_frame:5d} US={us_frame:5d} | "
        f"tot={visit_delta:+4d}f (txt={txt_delta:+3d}f, play={play_delta:+4d}f) | "
        f"cum={cum_delta:+4d}f | dist={end_dist:5.1f} | {method}",
        flush=True,
    )
    return records
