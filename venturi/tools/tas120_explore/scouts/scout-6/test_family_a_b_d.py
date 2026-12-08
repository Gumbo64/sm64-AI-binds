#!/usr/bin/env python3
"""Slice 6 Live JP ROM Forensic + Intervention Tester:
Tests exact divergence mechanics and targeted interventions on:
  - V018 (BoB:S1, Family A)
  - V019 (BoB:100c+S2, Family A)
  - V023 (BBH:S1, Family A)
  - V027 (BBH:100c+S2, Family D + Pure RNG)
  - V041 (HMC:100c+S2, Extreme RNG + GT)
  - V053 (LLL:100c+S5, Family B A2=3 shell wall-bonk + RNG+GT)
  - V057 (SSL:100c+S6, Pure RNG)
"""
import json
import struct
import sys
import time

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, f"{ROOT}/tools/jp_port")
sys.path.insert(0, f"{ROOT}/tools/tas120_explore")

import jp_core as jc
import audit_jp_divergence as ajd
from sm64_binds import SM64GameGenerator, GamePad

TARGETS = [18, 19, 23, 27, 41, 53, 57]


def capture_us_snapshots():
    us_hdr, us_pads = jc.load_m64(jc.US_M64)
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    g_us_b, _, g_jp, _ = jc.boot_us_and_jp(us_gen, jp_gen, us_pads)
    jp_idle_chunks = jc.dump_mutable(jp_gen, g_jp)
    del g_us_b

    g_us = us_gen.create_game()
    su = jc.FastState(g_us, jc.US)
    sj = jc.FastState(g_jp, jc.JP)

    jm = json.load(open(f"{ROOT}/tools/tas120_explore/jp_visit_matrix_109_final.json"))
    jvs = {v["visit_idx"]: v for v in (jm["visits"] if isinstance(jm, dict) else jm)}

    by_entry = {jvs[t]["entry_frame"]: jvs[t] for t in TARGETS}
    by_exit = {jvs[t]["exit_frame"]: jvs[t] for t in TARGETS}
    max_f = max(jvs[t]["exit_frame"] for t in TARGETS) + 5

    snaps = {}
    active_v = None
    spawn_captured = False
    last_wd_by_lv = {}
    prev_frame_rng = su.rng
    prev_frame_gt = su.gt

    for f in range(1, max_f + 1):
        wd = ajd.read_bytes(su.base, jc.US["sWarpDest"], 6)
        if wd[0] != 0 and wd[1] != 0:
            last_wd_by_lv[wd[1]] = (wd, su.rng, su.gt)
        prev_frame_rng = su.rng
        prev_frame_gt = su.gt

        g_us.step_game(us_pads[f - 1])

        if f in by_entry:
            active_v = by_entry[f]
            spawn_captured = False
            idx = active_v["visit_idx"]
            snaps[idx] = {
                "visit": active_v,
                "us_start_cs": su.course_stars,
                "us_start_sf": su.save_flags,
            }

        if active_v is not None:
            idx = active_v["visit_idx"]
            target_lv = active_v["level"]
            if not spawn_captured and su.level == target_lv and not su.act_select and su.play_mode == 0 and su.action != 0 and su.action != 0x1300:
                spawn_captured = True
                wd_info = last_wd_by_lv.get(target_lv)
                if wd_info is None:
                    wd_bytes = struct.pack("<BBBBBB", 2, target_lv, su.area, 0x0A, 0, 0)
                    rng_pre, gt_pre = prev_frame_rng, prev_frame_gt
                else:
                    wd_bytes, rng_pre, gt_pre = wd_info
                snaps[idx]["us_spawn_chunks"] = jc.dump_mutable(us_gen, g_us)
                snaps[idx]["snap"] = {
                    "spawn_frame": f,
                    "spawn_level": su.level,
                    "spawn_area": su.area,
                    "act": active_v["act"] if active_v["act"] > 0 else su.act,
                    "course": jc.read_i16(su.base, jc.US["gCurrCourseNum"]),
                    "ttc_speed": su.ttc_speed,
                    "painting_y": jc.read_f32(su.base, jc.US["gPaintingMarioYEntry"]),
                    "last_course": jc.read_i16(su.base, jc.US["gLastCompletedCourseNum"]),
                    "stars": su.stars,
                    "coins": su.coins,
                    "health": su.health,
                    "lives": jc.read_i8(su.base, jc.US["gMarioStates"] + jc.MARIO_numLives),
                    "prev_stars_dlg": jc.read_i16(su.base, jc.US["gMarioStates"] + jc.MARIO_prevNumStarsForDialog),
                    "save_file0": ajd.read_bytes(su.base, jc.US["gSaveBuffer"], jc.SAVE_FILE_STRIDE),
                    "sel_flags": ajd.read_bytes(su.base, jc.US["sSelectionFlags"], 2),
                    "cam_flags": ajd.read_bytes(su.base, jc.US["gCameraMovementFlags"], 2),
                    "c_side_yaw": ajd.read_bytes(su.base, jc.US["sCSideButtonYaw"], 2),
                    "swim_str": ajd.read_bytes(su.base, jc.US["sSwimStrength"], 2),
                    "m_flags": ajd.read_bytes(su.base, jc.US["gMarioStates"] + 4, 4),
                    "m_slide_twirl": ajd.read_bytes(su.base, jc.US["gMarioStates"] + 56, 4),
                    "m_slide_vel": ajd.read_bytes(su.base, jc.US["gMarioStates"] + 88, 8),
                    "m_peak_qs": ajd.read_bytes(su.base, jc.US["gMarioStates"] + 112, 8),
                    "cam_bss": ajd.read_bytes(su.base, jc.US["gLakituState"], 0x260),
                    "cam_struct": ajd.read_bytes(su.base, jc.read_u32(su.base, jc.US["gCamera"]), 64) if jc.read_u32(su.base, jc.US["gCamera"]) > 0x10000 else None,
                    "warp_dest": wd_bytes,
                    "rng_pre_spawn": rng_pre,
                    "gt_pre_spawn": gt_pre,
                    "spawn_rng": su.rng,
                    "spawn_gt": su.gt,
                }

        if f in by_exit:
            idx = by_exit[f]["visit_idx"]
            snaps[idx]["us_end_cs"] = su.course_stars
            snaps[idx]["us_end_sf"] = su.save_flags
            snaps[idx]["us_end_stars"] = su.stars
            snaps[idx]["us_end_coins"] = su.coins
            active_v = None

    return us_gen, jp_gen, g_us, g_jp, su, sj, us_pads, jp_idle_chunks, snaps


def run_trace_and_intervene(us_gen, jp_gen, g_us, g_jp, su, sj, us_pads, jp_base, sp,
                            match_rng=True, match_gt=True, overrides=None,
                            pd_gain=None, verbose=False):
    v = sp["visit"]
    snap = sp["snap"]
    rng_val = snap["rng_pre_spawn"] if match_rng else (snap["rng_pre_spawn"] ^ 0x5A3C)
    gt_val = snap["gt_pre_spawn"] if match_gt else (snap["gt_pre_spawn"] - 67)
    ok_warp = ajd.warp_jp_to_spawn(
        jp_gen, g_jp, sj, jp_base, snap,
        rng_val, gt_val, snap["spawn_rng"], snap["spawn_gt"], match_rng, match_gt
    )
    jc.restore_mutable(us_gen, g_us, sp["us_spawn_chunks"])
    su.refresh_base()

    entry_dist = su.pos_dist(sj)
    u_start = snap["spawn_frame"]
    u_exit = v["exit_frame"]
    jp_start_cs = sj.course_stars
    jp_start_sf = sj.save_flags

    sess = jc.LockstepSession(g_us, u_start, g_jp, us_pads, jp_pads_out=[], jp_gen=jp_gen, pd_gain=pd_gain)

    first_diff = None
    trace = []
    max_steps = (u_exit - u_start) + 400
    steps = 0

    while sess.u_idx < u_exit and steps < max_steps:
        rel = sess.u_idx - u_start
        if overrides and rel in overrides:
            ov = overrides[rel]
            if ov == "EXTRA_JP_NEUTRAL":
                sess._step_jp(jc.NEUTRAL_PAD)
            else:
                sess._step_us()
                sess._step_jp(ov)
        else:
            sess.step_once()
        steps += 1

        d = su.pos_dist(sj)
        if verbose:
            trace.append((
                sess.u_idx - u_start,
                sess.u_idx,
                len(sess.jp_pads),
                round(d, 2),
                hex(su.action), hex(sj.action),
                tuple(round(x, 1) for x in su.pos),
                tuple(round(x, 1) for x in sj.pos),
                round(su.fvel, 1), round(sj.fvel, 1),
                su.coins, sj.coins,
                su.stars, sj.stars,
                su.dialog, sj.dialog,
                hex(su.time_stop), hex(sj.time_stop),
                su.rng, sj.rng,
            ))
        if first_diff is None and (d > 1.5 or (su.action != sj.action and su.action not in jc.DIALOG_ACTS and sj.action not in jc.DIALOG_ACTS)):
            first_diff = {
                "rel": sess.u_idx - u_start,
                "u_idx": sess.u_idx,
                "jp_len": len(sess.jp_pads),
                "dist": round(d, 2),
                "u_act": hex(su.action), "j_act": hex(sj.action),
                "u_pos": [round(x, 1) for x in su.pos],
                "j_pos": [round(x, 1) for x in sj.pos],
                "u_fv": round(su.fvel, 2), "j_fv": round(sj.fvel, 2),
                "u_coins": su.coins, "j_coins": sj.coins,
                "u_dlg": su.dialog, "j_dlg": sj.dialog,
            }

    req_stars = jc.target_star_bits(sp["us_start_cs"], sp["us_end_cs"])
    req_sf = jc.target_sf_bits(sp["us_start_sf"], sp["us_end_sf"])
    passed = jc.check_jp_only_passed(v, sj, req_stars, req_sf, jp_start_cs, jp_start_sf, su.level)
    end_cs = sj.course_stars
    stars_gained = sum(bin(end_cs[c] & ~jp_start_cs[c]).count("1") for c in range(len(end_cs)))
    exp_stars = sum(bin(b).count("1") for b in req_stars)
    return {
        "ok_warp": ok_warp,
        "entry_dist": round(entry_dist, 2),
        "passed": passed,
        "stars_gained": f"{stars_gained}/{exp_stars}",
        "jp_coins": sj.coins,
        "us_coins": su.coins,
        "jp_frames": len(sess.jp_pads),
        "us_frames": u_exit - u_start,
        "frame_delta": len(sess.jp_pads) - (u_exit - u_start),
        "end_dist": round(su.pos_dist(sj), 2),
        "first_diff": first_diff,
        "dialogs": sess.dialogs_synced,
        "trace": trace,
    }


def main():
    t0 = time.time()
    print("Booting US + JP and capturing spawn snapshots for Slice 6 targets...")
    us_gen, jp_gen, g_us, g_jp, su, sj, us_pads, jp_base, snaps = capture_us_snapshots()
    print(f"Captured {len(snaps)}/7 snapshots in {time.time()-t0:.1f}s\n")

    print("=" * 80)
    print("1. BASELINE MATCH_ALL TRACE (exact divergence window for each Slice 6 visit)")
    print("=" * 80)
    base_res = {}
    for t in TARGETS:
        sp = snaps[t]
        r = run_trace_and_intervene(us_gen, jp_gen, g_us, g_jp, su, sj, us_pads, jp_base, sp,
                                    match_rng=True, match_gt=True, verbose=True)
        base_res[t] = r
        v = sp["visit"]
        print(f"\nV{t:03d} {v['level_name']} A{v['act']} {v['stars_collected']} | warp={r['ok_warp']} entry_d={r['entry_dist']} | PASS={r['passed']} stars={r['stars_gained']} coins={r['jp_coins']}/{r['us_coins']} d_f={r['frame_delta']} end_d={r['end_dist']}")
        print(f"  first_diff: {r['first_diff']}")
        print(f"  dialogs: {r['dialogs']}")
        if r["first_diff"] and r["trace"]:
            frel = r["first_diff"]["rel"]
            print(f"  --- Window around rel={frel} ---")
            for row in r["trace"]:
                if frel - 6 <= row[0] <= frel + 6:
                    rel, uidx, jlen, d, ua, ja, up, jp, ufv, jfv, uc, jc_, us_, js_, ud, jd, uts, jts, urng, jrng = row
                    pad = us_pads[uidx - 1] if uidx - 1 < len(us_pads) else jc.NEUTRAL_PAD
                    print(f"    rel={rel:4d} u={uidx} j={jlen:4d} d={d:6.2f} act={ua}/{ja} fv={ufv:5.1f}/{jfv:5.1f} c={uc}/{jc_} dlg={ud}/{jd} pad=({pad.button:#x},{pad.stick_x},{pad.stick_y})")

    print("\n" + "=" * 80)
    print("2. FAMILY-A 1f-BRAKE & STICK-RELEASE SWEEP (V018 BoB:S1, V019 BoB:100c+S2, V023 BBH:S1)")
    print("=" * 80)
    for t in [18, 19, 23]:
        sp = snaps[t]
        r0 = base_res[t]
        if not r0["first_diff"]:
            print(f"V{t:03d}: already 0 diff!")
            continue
        dlg_rel = None
        for row in r0["trace"]:
            if row[4] == "0x20001306" and row[5] != "0x20001306":
                dlg_rel = row[0]
                break
        if dlg_rel is None:
            dlg_rel = r0["first_diff"]["rel"]
        print(f"\n--- V{t:03d} ({sp['visit']['level_name']}): target dlg_rel={dlg_rel} ---")
        best = None
        for k in range(1, 7):
            for width in [1, 2, 3]:
                for mode in ["neutral", "keep_btn_zero_stick", "opp_stick", "half_stick", "z_crouch"]:
                    ov = {}
                    for w in range(width):
                        r_f = dlg_rel - k + w
                        if r_f < 0:
                            continue
                        orig = us_pads[sp["snap"]["spawn_frame"] + r_f]
                        if mode == "neutral":
                            ov[r_f] = GamePad(0, 0, 0)
                        elif mode == "keep_btn_zero_stick":
                            ov[r_f] = GamePad(orig.button, 0, 0)
                        elif mode == "opp_stick":
                            ov[r_f] = GamePad(0, max(-127, min(127, -orig.stick_x)), max(-127, min(127, -orig.stick_y)))
                        elif mode == "half_stick":
                            ov[r_f] = GamePad(orig.button, orig.stick_x // 2, orig.stick_y // 2)
                        elif mode == "z_crouch":
                            ov[r_f] = GamePad(jc.Z_TRIG, 0, 0)
                    for pd in [None, (0.6, 0.3, 40)]:
                        res = run_trace_and_intervene(us_gen, jp_gen, g_us, g_jp, su, sj, us_pads, jp_base, sp,
                                                      match_rng=True, match_gt=True, overrides=ov, pd_gain=pd)
                        post_d = res["dialogs"][0]["post_dist"] if res["dialogs"] else 9999.0
                        cand = (res["passed"], res["stars_gained"], post_d, res["end_dist"], k, width, mode, pd, res["frame_delta"], res["jp_coins"])
                        if res["passed"] or post_d < 15.0:
                            print(f"  HIT k=-{k} w={width} {mode:19s} pd={pd}: PASS={res['passed']} stars={res['stars_gained']} coins={res['jp_coins']}/{res['us_coins']} post_dlg_d={post_d:5.2f} end_d={res['end_dist']:6.1f} df={res['frame_delta']:+d}")
                        if best is None or (cand[0], -cand[2]) > (best[0], -best[2]):
                            best = cand
        print(f"  BEST V{t:03d}: {best}")

    print("\n" + "=" * 80)
    print("3. FAMILY-D COLLISION MICRO-NUDGE (V027 BBH:100c+S2 around rel=1461)")
    print("=" * 80)
    sp27 = snaps[27]
    r27 = base_res[27]
    if r27["first_diff"]:
        frel = r27["first_diff"]["rel"]
        print(f"V027 first_diff rel={frel}")
        best27 = None
        for k in range(1, 12):
            for mode in ["a_btn", "neutral", "yaw_plus", "yaw_minus", "stick_half", "b_btn", "z_btn"]:
                ov = {}
                r_f = frel - k
                orig = us_pads[sp27["snap"]["spawn_frame"] + r_f]
                if mode == "a_btn":
                    ov[r_f] = GamePad(orig.button | jc.A_BTN, orig.stick_x, orig.stick_y)
                elif mode == "neutral":
                    ov[r_f] = GamePad(0, 0, 0)
                elif mode == "yaw_plus":
                    ov[r_f] = jc.turned_pad(orig, 1024)
                elif mode == "yaw_minus":
                    ov[r_f] = jc.turned_pad(orig, -1024)
                elif mode == "stick_half":
                    ov[r_f] = GamePad(orig.button, orig.stick_x // 2, orig.stick_y // 2)
                elif mode == "b_btn":
                    ov[r_f] = GamePad(orig.button | jc.B_BTN, orig.stick_x, orig.stick_y)
                elif mode == "z_btn":
                    ov[r_f] = GamePad(orig.button | jc.Z_TRIG, orig.stick_x, orig.stick_y)
                for pd in [None, (0.8, 0.3, 45)]:
                    res = run_trace_and_intervene(us_gen, jp_gen, g_us, g_jp, su, sj, us_pads, jp_base, sp27,
                                                  match_rng=True, match_gt=True, overrides=ov, pd_gain=pd)
                    if res["passed"] or res["end_dist"] < 200.0 or res["jp_coins"] >= 95:
                        print(f"  V027 k=-{k} {mode:10s} pd={pd}: PASS={res['passed']} stars={res['stars_gained']} coins={res['jp_coins']}/{res['us_coins']} end_d={res['end_dist']:6.1f} df={res['frame_delta']:+d}")
                    if best27 is None or (res["passed"], res["jp_coins"], -res["end_dist"]) > (best27[0], best27[1], -best27[2]):
                        best27 = (res["passed"], res["jp_coins"], res["end_dist"], k, mode, pd, res["stars_gained"])
        print(f"  BEST V027: {best27}")

    print("\n" + "=" * 80)
    print("4. FAMILY-B SHELL WALL-BONK AVOIDANCE SWEEP (V053 LLL:100c+S5 around rel=325)")
    print("=" * 80)
    sp53 = snaps[53]
    r53 = base_res[53]
    if r53["first_diff"]:
        frel = r53["first_diff"]["rel"]
        print(f"V053 first_diff rel={frel}")
        best53 = None
        for k in [2, 4, 6, 8, 12, 16]:
            for w in [2, 4, 6]:
                for da in [-4096, -2048, -1024, 1024, 2048, 4096]:
                    ov = {}
                    for i in range(w):
                        r_f = frel - k + i
                        if r_f >= 0:
                            orig = us_pads[sp53["snap"]["spawn_frame"] + r_f]
                            ov[r_f] = jc.turned_pad(orig, da)
                    res = run_trace_and_intervene(us_gen, jp_gen, g_us, g_jp, su, sj, us_pads, jp_base, sp53,
                                                  match_rng=True, match_gt=True, overrides=ov, pd_gain=(0.8, 0.3, 50))
                    if res["passed"] or res["jp_coins"] >= 60:
                        print(f"  V053 k=-{k:2d} w={w} da={da:+5d}: PASS={res['passed']} stars={res['stars_gained']} coins={res['jp_coins']}/{res['us_coins']} end_d={res['end_dist']:6.1f} df={res['frame_delta']:+d}")
                    if best53 is None or (res["passed"], res["jp_coins"], -res["end_dist"]) > (best53[0], best53[1], -best53[2]):
                        best53 = (res["passed"], res["jp_coins"], res["end_dist"], k, w, da, res["stars_gained"])
        print(f"  BEST V053: {best53}")

    print(f"\nTotal elapsed: {time.time()-t0:.1f}s")


if __name__ == "__main__":
    main()
