#!/usr/bin/env python3
"""Single-pass US 7310M + JP chain telemetry extractor for Segment Reorganization study."""
import json
import math
import os
import sys
import time

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools")
from gpu_matrix import ensure_paths
ensure_paths()
import jp_core
from gpu_matrix.state_hash import RNG_INDEX, RNG_CYCLE_LEN

OUT_PATH = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/gpu_matrix/reorg_telemetry.json"
FACTS_PATH = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/tas120_explore/visit_facts_109.json"
MATRIX_PATH = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/tas120_explore/jp_visit_matrix_109_final.json"
REROUTE_PATH = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/tas120_explore/jp120_reroutability_109.json"
PROG_PATH = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port/chain/progress.json"


def main():
    t0 = time.time()
    with open(MATRIX_PATH) as f:
        vm_visits = json.load(f)["visits"]
    with open(FACTS_PATH) as f:
        vfacts = json.load(f)
    with open(PROG_PATH) as f:
        prog = json.load(f)
    with open(jp_core.ROUTE_JSON) as f:
        route_json = json.load(f)

    # Boot US game only
    gen_us = jp_core.SM64GameGenerator.from_file(jp_core.US_ROM)
    g_us = gen_us.create_game()
    fs_us = jp_core.FastState(g_us, jp_core.US)
    _hdr, pads_us = jp_core.load_m64(jp_core.US_M64)
    print(f"Booted US & loaded {len(pads_us)} US pads in {time.time()-t0:.2f}s")

    # Build visit ranges from route_json / vm_visits
    r_visits = route_json["visits"] if isinstance(route_json, dict) and "visits" in route_json else route_json
    print(f"route_json visits={len(r_visits)}, vm_visits={len(vm_visits)}")
    print("r_visits[0] keys:", list(r_visits[0].keys()))
    print("vm_visits[0] keys:", list(vm_visits[0].keys()))

    # Extract start/end frames for all 109 visits
    # Let's check exact keys in r_visits and vm_visits
    v_meta = []
    for i, rv in enumerate(r_visits):
        mv = vm_visits[i]
        fv = vfacts[str(i)]
        s_f = rv.get("entry_frame", rv.get("start_frame", mv.get("start_frame", mv.get("us_start"))))
        e_f = rv.get("exit_frame", rv.get("end_frame", mv.get("end_frame", mv.get("us_end"))))
        v_meta.append({
            "idx": i,
            "level": rv.get("level", mv.get("level")),
            "level_name": rv.get("level_name", mv.get("level_name")),
            "act": rv.get("act", mv.get("act")),
            "stars": rv.get("stars_collected", mv.get("stars_collected", [])),
            "start_f": s_f,
            "end_f": e_f,
            "axis1": mv.get("axis1_stitching"),
            "axis2": mv.get("axis2_version_diff"),
            "rng_ticks": mv.get("rng_ticks"),
            "lives_before": fv.get("lives_before"),
            "lives_after": fv.get("lives_after"),
            "max_coins": fv.get("max_coins"),
            "hub_before_label": fv.get("hub_before"),
            "end_act": fv.get("end_act"),
            "end_lv": fv.get("end_lv"),
        })

    # Map frame -> visit idx
    start_map = {v["start_f"]: v["idx"] for v in v_meta}
    end_map = {v["end_f"]: v["idx"] for v in v_meta}

    # Also track per-visit detailed telemetry during single replay
    visit_stats = {i: {
        "star_grabs": [],
        "death_frames": [],
        "entry_state": None,
        "exit_state": None,
        "first_course_frame": None,
        "first_control_frame": None,
        "ttc_speed_entry": None,
        "hub_before_frames": [],
    } for i in range(len(v_meta))}

    # Track hub segments between visits
    # Between v[i-1].end_f and v[i].start_f
    hub_windows = {}
    for i in range(len(v_meta)):
        h_start = v_meta[i - 1]["end_f"] + 1 if i > 0 else 0
        h_end = v_meta[i]["start_f"]
        hub_windows[i] = (h_start, h_end)

    # Single replay of all 128,808 frames!
    prev_stars = 0
    prev_lives = 4
    prev_lv = 0
    cur_v = -1
    # Map every frame to active visit or hub_before visit
    # Efficient pointer
    next_v_idx = 0
    n_v = len(v_meta)

    hub_trace = {i: {
        "start_f": hub_windows[i][0],
        "end_f": hub_windows[i][1],
        "dur": hub_windows[i][1] - hub_windows[i][0],
        "start_pos": None,
        "end_pos": None,
        "start_lv": None,
        "end_lv": None,
        "idle_frames": 0,
        "neutral_input_frames": 0,
        "act_select_frames": 0,
        "first_ctrl_f": None,
        "last_hub_f": None,
        "start_rng": None,
        "end_rng": None,
        "start_gt": None,
        "end_gt": None,
        "ttc_speed_at_end": None,
    } for i in range(n_v)}

    # Also track clock hand in L6A2 during V093..V106!
    clock_samples = []

    t_sim = time.time()
    for f_idx, pad in enumerate(pads_us):
        g_us.step_game(pad)
        lv = fs_us.level
        area = fs_us.area
        stars = fs_us.stars
        lives = jp_core.read_i8(fs_us.base, jp_core.US["gMarioStates"] + jp_core.MARIO_numLives)
        act = fs_us.action
        pos = fs_us.pos
        rng = fs_us.rng
        gt = fs_us.gt
        ttc_spd = jp_core.read_i16(fs_us.base, jp_core.US["gTTCSpeedSetting"])

        # Advance visit pointer
        while next_v_idx < n_v and f_idx > v_meta[next_v_idx]["end_f"]:
            next_v_idx += 1

        if next_v_idx < n_v:
            vm_cur = v_meta[next_v_idx]
            if f_idx < vm_cur["start_f"]:
                # In hub window before next_v_idx
                ht = hub_trace[next_v_idx]
                if ht["start_pos"] is None:
                    ht["start_pos"] = [round(p, 1) for p in pos]
                    ht["start_lv"] = f"L{lv}A{area}"
                    ht["start_rng"] = rng
                    ht["start_gt"] = gt
                ht["end_pos"] = [round(p, 1) for p in pos]
                ht["end_lv"] = f"L{lv}A{area}"
                ht["end_rng"] = rng
                ht["end_gt"] = gt
                ht["ttc_speed_at_end"] = ttc_spd
                if lv == 6:
                    ht["last_hub_f"] = f_idx
                if act == jp_core.ACT_IDLE:
                    ht["idle_frames"] += 1
                if pad.button == 0 and pad.stick_x == 0 and pad.stick_y == 0:
                    ht["neutral_input_frames"] += 1
                # Check act select menu mode (playMode or level transition)
                if lv != 6 and lv != 16 and lv != 26:
                    ht["act_select_frames"] += 1
                if ht["first_ctrl_f"] is None and lv in (6, 16, 26) and (act & jp_core.ACT_GROUP_MASK) != jp_core.ACT_GROUP_CUTSCENE:
                    ht["first_ctrl_f"] = f_idx
                if next_v_idx >= 93 and next_v_idx <= 107 and lv == 6 and area == 2:
                    if f_idx % 10 == 0 or f_idx == vm_cur["start_f"] - 1:
                        clock_samples.append({
                            "f": f_idx, "before_v": next_v_idx, "gt": gt, "rng": rng,
                            "pos": [round(p, 1) for p in pos], "act": f"0x{act:x}",
                            "ttc_spd": ttc_spd,
                        })
            elif vm_cur["start_f"] <= f_idx <= vm_cur["end_f"]:
                vs = visit_stats[next_v_idx]
                if f_idx == vm_cur["start_f"]:
                    vs["entry_state"] = {
                        "f": f_idx, "lv": f"L{lv}A{area}", "act": f"0x{act:x}",
                        "pos": [round(p, 1) for p in pos], "rng": rng, "gt": gt,
                        "lives": lives, "stars": stars, "ttc_spd": ttc_spd,
                    }
                    vs["ttc_speed_entry"] = ttc_spd
                if vs["first_course_frame"] is None and lv == vm_cur["level"]:
                    vs["first_course_frame"] = f_idx
                if vs["first_control_frame"] is None and lv == vm_cur["level"] and (act & jp_core.ACT_GROUP_MASK) != jp_core.ACT_GROUP_CUTSCENE:
                    vs["first_control_frame"] = f_idx
                if stars > prev_stars:
                    vs["star_grabs"].append({
                        "f": f_idx,
                        "rel": f_idx - vm_cur["start_f"],
                        "stars": stars,
                        "lv": f"L{lv}A{area}",
                        "pos": [round(p, 1) for p in pos],
                        "act": f"0x{act:x}",
                        "coins": fs_us.coins,
                        "lives": lives,
                    })
                if lives < prev_lives:
                    vs["death_frames"].append({
                        "f": f_idx,
                        "rel": f_idx - vm_cur["start_f"],
                        "lives_after": lives,
                        "lv": f"L{lv}A{area}",
                        "pos": [round(p, 1) for p in pos],
                        "act": f"0x{act:x}",
                    })
                if f_idx == vm_cur["end_f"]:
                    vs["exit_state"] = {
                        "f": f_idx, "lv": f"L{lv}A{area}", "act": f"0x{act:x}",
                        "pos": [round(p, 1) for p in pos], "rng": rng, "gt": gt,
                        "lives": lives, "stars": stars, "ttc_spd": ttc_spd,
                    }

        prev_stars = stars
        prev_lives = lives
        prev_lv = lv

    print(f"Replayed {len(pads_us)} US frames in {time.time()-t_sim:.2f}s ({len(pads_us)/(time.time()-t_sim):.0f} fps)")

    # Combine & summarize
    combined = []
    for i, vm in enumerate(v_meta):
        vs = visit_stats[i]
        ht = hub_trace[i]
        # compute star-grab-to-exit duration (from LAST star grab in visit to end_f, and to next hub control)
        last_grab_to_end = None
        last_grab_to_next_ctrl = None
        if vs["star_grabs"]:
            lg_f = vs["star_grabs"][-1]["f"]
            last_grab_to_end = vm["end_f"] - lg_f
            if i + 1 < n_v and hub_trace[i + 1]["first_ctrl_f"] is not None:
                last_grab_to_next_ctrl = hub_trace[i + 1]["first_ctrl_f"] - lg_f
        is_death = len(vs["death_frames"]) > 0 or (vm["lives_after"] < vm["lives_before"])
        combined.append({
            **vm,
            "dur": vm["end_f"] - vm["start_f"] + 1,
            "hub_before": ht,
            "entry_state": vs["entry_state"],
            "exit_state": vs["exit_state"],
            "first_course_frame": vs["first_course_frame"],
            "first_control_frame": vs["first_control_frame"],
            "ttc_speed_entry": vs["ttc_speed_entry"],
            "star_grabs": vs["star_grabs"],
            "death_frames": vs["death_frames"],
            "is_death_exit": is_death,
            "last_grab_to_end": last_grab_to_end,
            "last_grab_to_next_ctrl": last_grab_to_next_ctrl,
        })

    out = {
        "us_total_frames": len(pads_us),
        "visits": combined,
        "clock_samples_3f": clock_samples[:200],
    }
    with open(OUT_PATH, "w") as f:
        json.dump(out, f, indent=2)
    print(f"Wrote {OUT_PATH}")

    # Print key summaries for all 5 levers!
    print("\n=== LEVER 1: 3F CLOCK ROOM (V093..V107) ===")
    for i in range(93, 108):
        c = combined[i]
        hb = c["hub_before"]
        print(f"V{i:03d} {c['level_name']:7s} A{c['act']} stars={str(c['stars']):24s} "
              f"hub_before={hb['dur']:3d}f (idle={hb['idle_frames']:3d}f, neut={hb['neutral_input_frames']:3d}f, "
              f"{hb['start_lv']}->{hb['end_lv']}) dur={c['dur']:4d}f ttc_spd={c['ttc_speed_entry']} "
              f"entry_gt={c['entry_state']['gt'] if c['entry_state'] else None} "
              f"entry_rng=0x{c['entry_state']['rng']:04x}")

    print("\n=== LEVER 2: BASEMENT & ZERO-STAR TRANSITS (V029..V061) ===")
    for i in range(29, 62):
        c = combined[i]
        hb = c["hub_before"]
        if not c["stars"] or i in (29, 30, 36, 37, 38, 39, 40, 41, 47, 48, 53, 54, 59, 60, 61):
            print(f"V{i:03d} {c['level_name']:7s} A{c['act']} stars={str(c['stars']):26s} "
                  f"hub_before={hb['dur']:3d}f ({hb['start_lv']} {hb['start_pos']} -> {hb['end_lv']} {hb['end_pos']}) "
                  f"dur={c['dur']:4d}f")

    print("\n=== LEVER 3: DEATH-EXITS vs NORMAL STAR-EXITS ===")
    death_durs = []
    norm_durs = []
    for c in combined:
        if c["is_death_exit"]:
            death_durs.append((c["idx"], c["level_name"], c["stars"], c["last_grab_to_end"], c["last_grab_to_next_ctrl"], c["hub_before"]["dur"], c["lives_before"], c["lives_after"]))
        elif c["last_grab_to_end"] is not None and c["level"] not in (6, 16, 26, 30, 33, 34):
            norm_durs.append((c["idx"], c["level_name"], c["stars"], c["last_grab_to_end"], c["last_grab_to_next_ctrl"]))
    print("7310M Death-Exits:")
    for row in death_durs:
        print(" ", row)
    norm_vals = [r[3] for r in norm_durs if r[3] is not None]
    norm_ctrl = [r[4] for r in norm_durs if r[4] is not None]
    print(f"Normal course star-exits (n={len(norm_vals)}): grab->end median={sorted(norm_vals)[len(norm_vals)//2]}f min={min(norm_vals)}f max={max(norm_vals)}f")
    print(f"Normal course star-exits (n={len(norm_ctrl)}): grab->next_hub_ctrl median={sorted(norm_ctrl)[len(norm_ctrl)//2]}f min={min(norm_ctrl)}f max={max(norm_ctrl)}f")
    # Lives curve
    max_lives = max(c["lives_after"] for c in combined)
    end_lives = combined[-1]["lives_after"]
    print(f"Lives trajectory: start=4, max={max_lives}, end={end_lives}, 100c_count=15")

if __name__ == "__main__":
    main()
