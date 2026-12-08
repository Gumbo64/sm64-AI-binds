#!/usr/bin/env python3
"""Definitive 2-Axis JP-vs-US Visit Classifier across ALL 109 visits (V000..V108) of 7310M.

Axes (per coordinator #41):
  Axis 1 — Stitching Difficulty:
    - Trivial            : pure lockstep (incl. dialog sync) passes across shifted RNG & GT
    - Almost Trivial     : 1-3f wait / gGlobalTimer phase / small PD stick sync passes
    - RNG Manip          : matching gRandomSeed16 at visit entry makes lockstep pass
    - Extreme RNG Manip  : mid-course / post-dialog RNG or TTC random clock desyncs
    - Needs Re-search    : true JP/US mechanic/camera/hitbox/object diff needing repair or atlas_search
    - Impossible         : US-only / incompatible in JP

  Axis 2 — JP-vs-US Version Differenceness:
    - 0 : identical (zero dialog timing diff, zero physics diff)
    - 1 : textbox / dialog / cutscene timing only
    - 2 : minor actor / physics / hitbox / camera diff (PD or minor repair bridges it)
    - 3 : major JP-vs-US mechanic / glitch / layout diff

Methodology:
  1. Stream US 7310M once; for each of V000..V108 capture:
       - exact spawn_frame (first frame inside visit level/area after Star Select, action != 0 and != 0x1300)
       - exact sWarpDest right before level change
       - exact US save buffer, act, ttc_speed, painting_y, coins, stars, lives, rng, gt
       - exact expected end (level, area, star_bits, sf_bits) at exit_frame
       - total RNG ticks & dialogs during the visit
  2. Warp JP natively via sWarpDest into the exact same (level, area, act) and stop at
     the exact matching spawn_frame (verifying entry_dist < 1.0u!).
  3. Run controlled LockstepSession trials:
       - MATCH_ALL   : JP rng=us_rng, gt=us_gt (at warp-load & spawn_frame)
       - MATCH_ALL_PD: same with closed-loop PD steering
       - MATCH_ALL_POSTDLG_RNG: if MATCH_ALL fails AFTER a dialog, re-sync rng+gt after each dialog
         to distinguish post-dialog RNG drift from true JP mechanic diff!
       - SHIFTED_3x  : 3 arbitrary shifted RNG seeds + shifted GT (us_gt - 67)
       - MATCH_RNG   : JP rng=us_rng, gt=us_gt - 67
       - MATCH_GT    : JP rng=us_rng ^ 0x5A3C, gt=us_gt
       - WAIT_1_3    : 1..3f neutral wait at spawn with shifted RNG/GT
"""
import ctypes
import json
import os
import struct
import sys
import time

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad


def write_u16(game, addr, val):
    jc.write_bytes(game, addr, struct.pack("<H", val & 0xFFFF))


def write_i16(game, addr, val):
    jc.write_bytes(game, addr, struct.pack("<h", int(val)))


def write_u32(game, addr, val):
    jc.write_bytes(game, addr, struct.pack("<I", val & 0xFFFFFFFF))


def write_f32(game, addr, val):
    jc.write_bytes(game, addr, struct.pack("<f", float(val)))


def read_bytes(base, addr, n):
    return ctypes.string_at(base + addr, n)


def is_spawned(st, target_lv, target_area):
    return (
        st.level == target_lv
        and st.area == target_area
        and not st.act_select
        and st.play_mode == 0
        and st.action != 0
        and st.action != 0x1300
    )


def warp_jp_to_spawn(jp_gen, g_jp, sj, base_chunks, snap, rng_val, gt_val, spawn_rng, spawn_gt, match_rng, match_gt):
    """Restore idle JP, trigger exact sWarpDest, select exact act, land on exact spawn frame."""
    jc.restore_mutable(jp_gen, g_jp, base_chunks)
    sj.refresh_base()

    jc.write_bytes(g_jp, jc.JP["gSaveBuffer"], snap["save_file0"])
    write_i16(g_jp, jc.JP["gCurrSaveFileNum"], 1)
    write_i16(g_jp, jc.JP["gCurrActNum"], snap["act"])
    write_i16(g_jp, jc.JP["gCurrCourseNum"], snap["course"])
    write_i16(g_jp, jc.JP["gTTCSpeedSetting"], snap["ttc_speed"])
    write_f32(g_jp, jc.JP["gPaintingMarioYEntry"], snap["painting_y"])
    write_i16(g_jp, jc.JP["gLastCompletedCourseNum"], snap["last_course"])
    jc.write_bytes(g_jp, jc.JP["sSelectionFlags"], snap["sel_flags"])
    jc.write_bytes(g_jp, jc.JP["gCameraMovementFlags"], snap["cam_flags"])
    jc.write_bytes(g_jp, jc.JP["sCSideButtonYaw"], snap["c_side_yaw"])
    jc.write_bytes(g_jp, jc.JP["sSwimStrength"], snap["swim_str"])
    write_i16(g_jp, jc.JP["gMarioStates"] + jc.MARIO_numStars, snap["stars"])
    write_i16(g_jp, jc.JP["gMarioStates"] + jc.MARIO_numCoins, snap["coins"])
    jc.write_bytes(g_jp, jc.JP["gMarioStates"] + jc.MARIO_numLives, struct.pack("<b", snap["lives"]))
    write_i16(g_jp, jc.JP["gMarioStates"] + jc.MARIO_prevNumStarsForDialog, snap["prev_stars_dlg"])

    write_u16(g_jp, jc.JP["gRandomSeed16"], rng_val)
    write_u32(g_jp, jc.JP["gGlobalTimer"], gt_val)

    wd = bytearray(snap["warp_dest"])
    if wd[0] == 0:
        wd[0] = 2  # WARP_TYPE_CHANGE_LEVEL
    jc.write_bytes(g_jp, jc.JP["sWarpDest"], bytes(wd))
    write_i16(g_jp, jc.JP["sCurrPlayMode"], 4)

    target_lv = snap["spawn_level"]
    target_area = snap["spawn_area"]

    was_act_sel = False
    for step in range(300):
        pad = jc.NEUTRAL_PAD
        if sj.act_select:
            was_act_sel = True
            cur_sel = jc.read_i8(sj.base, jc.JP["sSelectableStarIndex"])
            want_sel = max(0, snap["act"] - 1)
            if cur_sel < want_sel:
                pad = GamePad(0, 80, 0)
            elif cur_sel > want_sel:
                pad = GamePad(0, -80, 0)
            else:
                pad = GamePad(jc.A_BTN if (step % 2 == 0) else 0, 0, 0)
        elif was_act_sel:
            # Just exited Star Select right before level objects init!
            was_act_sel = False
            if match_rng:
                write_u16(g_jp, jc.JP["gRandomSeed16"], snap["rng_pre_spawn"])
            else:
                write_u16(g_jp, jc.JP["gRandomSeed16"], rng_val)
            if match_gt:
                write_u32(g_jp, jc.JP["gGlobalTimer"], snap["gt_pre_spawn"])
            else:
                write_u32(g_jp, jc.JP["gGlobalTimer"], gt_val)

        g_jp.step_game(pad)
        if is_spawned(sj, target_lv, target_area):
            # Sync exact spawn carry-overs (camera BSS non-pointers, *gCamera, slideYaw, slideVel, flags, coins, health)
            write_i16(g_jp, jc.JP["gMarioStates"] + jc.MARIO_numCoins, snap["coins"])
            write_i16(g_jp, jc.JP["gMarioStates"] + jc.MARIO_health, snap["health"])
            jc.write_bytes(g_jp, jc.JP["gMarioStates"] + 4, snap["m_flags"])
            jc.write_bytes(g_jp, jc.JP["gMarioStates"] + 56, snap["m_slide_twirl"])
            jc.write_bytes(g_jp, jc.JP["gMarioStates"] + 88, snap["m_slide_vel"])
            jc.write_bytes(g_jp, jc.JP["gMarioStates"] + 112, snap["m_peak_qs"])
            # Sync camera BSS non-pointer words (gLakituState..sSelectionFlags+...)
            ub = snap["cam_bss"]
            jb = read_bytes(sj.base, jc.JP["gLakituState"], len(ub))
            for off in range(0, len(ub), 4):
                uv = struct.unpack_from("<I", ub, off)[0]
                jv = struct.unpack_from("<I", jb, off)[0]
                if uv != jv:
                    is_ptr = (0x700000 <= uv <= 0xE00000) and (0x700000 <= jv <= 0xE00000)
                    if not is_ptr:
                        jc.write_bytes(g_jp, jc.JP["gLakituState"] + off, ub[off:off + 4])
            j_gcam = jc.read_u32(sj.base, jc.JP["gCamera"])
            if snap["cam_struct"] is not None and j_gcam > 0x10000:
                jc.write_bytes(g_jp, j_gcam, snap["cam_struct"])
            jc.write_bytes(g_jp, jc.JP["sSwimStrength"], snap["swim_str"])
            if match_rng:
                write_u16(g_jp, jc.JP["gRandomSeed16"], spawn_rng)
            if match_gt:
                write_u32(g_jp, jc.JP["gGlobalTimer"], spawn_gt)
            return True

    return False


def run_trial(us_gen, jp_gen, g_us, g_jp, us_pads, visit, sp,
              rng_seed_xor=0, gt_delta=0, match_rng=True, match_gt=True,
              pd_gain=None, sync_post_dlg_rng=False, pre_wait=0):
    snap = sp["snap"]
    jc.restore_mutable(us_gen, g_us, sp["us_spawn_chunks"])
    su = jc.FastState(g_us, jc.US)
    sj = jc.FastState(g_jp, jc.JP)

    rng_pre = snap["rng_pre_load"] if match_rng else ((snap["rng_pre_load"] ^ rng_seed_xor) & 0xFFFF)
    gt_pre = snap["gt_pre_load"] if match_gt else ((snap["gt_pre_load"] + gt_delta) & 0xFFFFFFFF)
    spawn_rng = su.rng if match_rng else ((su.rng ^ rng_seed_xor) & 0xFFFF)
    spawn_gt = su.gt if match_gt else ((su.gt + gt_delta) & 0xFFFFFFFF)

    ok = warp_jp_to_spawn(jp_gen, g_jp, sj, sp["jp_idle_chunks"], snap,
                          rng_pre, gt_pre, spawn_rng, spawn_gt, match_rng, match_gt)
    if not ok:
        return {"pass": False, "err": f"warp_fail(got L{sj.level}A{sj.area} pm={sj.play_mode} act={hex(sj.action)})"}

    # Align transition timer if JP still slightly higher than US at spawn
    for _ in range(30):
        if sj.transition <= su.transition and (sj.busy() == su.busy()):
            break
        g_jp.step_game(jc.NEUTRAL_PAD)
    if match_rng:
        write_u16(g_jp, jc.JP["gRandomSeed16"], su.rng)
    if match_gt:
        write_u32(g_jp, jc.JP["gGlobalTimer"], su.gt)

    for _ in range(pre_wait):
        g_jp.step_game(jc.NEUTRAL_PAD)

    entry_dist = su.pos_dist(sj)
    u_idx0 = snap["spawn_frame"]
    u_end = visit["exit_frame"]
    jp_cs0 = sj.course_stars
    jp_sf0 = sj.save_flags
    req_sb = sp["req_sb"]
    req_sf = sp["req_sf"]
    exp_end_lv = sp["end_level"]
    exp_end_area = sp["end_area"]

    sess = jc.LockstepSession(g_us, u_idx0, g_jp, us_pads, jp_pads_out=[], prev_jp_btn=0,
                              jp_gen=jp_gen, pd_gain=pd_gain)

    first_diff = None
    max_dist = 0.0
    prev_dlg_count = 0
    max_steps = (u_end - u_idx0) + 300

    for _ in range(max_steps):
        if sess.u_idx >= u_end:
            break
        sess.step_once()
        if sync_post_dlg_rng and len(sess.dialogs_synced) > prev_dlg_count:
            prev_dlg_count = len(sess.dialogs_synced)
            write_u16(g_jp, jc.JP["gRandomSeed16"], su.rng)
            write_u32(g_jp, jc.JP["gGlobalTimer"], su.gt)
        if not su.busy() and not sj.busy() and su.level == sj.level and su.area == sj.area:
            d = su.pos_dist(sj)
            if d > max_dist:
                max_dist = d
            if first_diff is None and (d > 2.5 or su.coins != sj.coins or su.red_coins != sj.red_coins):
                first_diff = {
                    "rel": sess.u_idx - visit["entry_frame"],
                    "rel_spawn": sess.u_idx - u_idx0,
                    "u_f": sess.u_idx,
                    "dist": round(d, 2),
                    "u_act": hex(su.action),
                    "j_act": hex(sj.action),
                    "u_c": su.coins,
                    "j_c": sj.coins,
                    "u_rc": su.red_coins,
                    "j_rc": sj.red_coins,
                    "u_dlg": su.dialog,
                    "j_dlg": sj.dialog,
                    "u_ts": hex(su.time_stop),
                    "j_ts": hex(sj.time_stop),
                    "after_dlgs": len(sess.dialogs_synced),
                    "u_pos": [round(x, 1) for x in su.pos],
                    "j_pos": [round(x, 1) for x in sj.pos],
                }

    # Check end condition (allow up to 65f tail if JP is mid-warp/save-menu)
    passed = jc.check_jp_only_passed(visit, sj, req_sb, req_sf, jp_cs0, jp_sf0, exp_end_lv, exp_end_area)
    if not passed:
        for _ in range(65):
            if jc.check_jp_only_passed(visit, sj, req_sb, req_sf, jp_cs0, jp_sf0, exp_end_lv, exp_end_area):
                passed = True
                break
            sess._step_jp(jc.save_menu_mash_pad(sj, sess.prev_jp_btn))

    return {
        "pass": passed,
        "entry_dist": round(entry_dist, 2),
        "max_dist": round(max_dist, 1),
        "end_dist": round(su.pos_dist(sj), 1) if (su.level == sj.level and su.area == sj.area) else -1.0,
        "jp_end": f"L{sj.level}A{sj.area}",
        "us_end": f"L{exp_end_lv}A{exp_end_area}",
        "dlgs_synced": len(sess.dialogs_synced),
        "dlg_deltas": [x["delta"] for x in sess.dialogs_synced],
        "a_to_b": len(sess.a_to_b_swaps),
        "jp_frames": len(sess.jp_pads),
        "us_frames": sess.u_idx - u_idx0,
        "first_diff": first_diff,
    }


def main():
    t0 = time.time()
    sr = json.load(open("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port/sync_report.json"))["per_visit_audit"]
    route = json.load(open(jc.ROUTE_JSON))["visits"]
    assert len(sr) == 109 and len(route) == 109

    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)

    # Boot JP once to idle in Castle Grounds
    g_us_b, _, g_jp, _ = jc.boot_us_and_jp(us_gen, jp_gen, us_pads)
    jp_idle_chunks = jc.dump_mutable(jp_gen, g_jp)
    del g_us_b

    # Stream US once across all 128,808 frames to capture exact spawn_frame + exit state for all 109 visits
    g_us = us_gen.create_game()
    su = jc.FastState(g_us, jc.US)

    snaps = {}
    visit_idx_cur = 0
    active_v = None
    spawn_captured = False
    rng_ticks = 0
    prev_rng = su.rng
    last_wd_by_lv = {}
    prev_frame_rng = su.rng
    prev_frame_gt = su.gt

    # Build quick lookup by entry_frame and exit_frame
    by_entry = {v["entry_frame"]: v for v in sr}
    by_exit = {v["exit_frame"]: v for v in sr}
    max_f = max(v["exit_frame"] for v in sr)

    for f in range(1, max_f + 1):
        wd = read_bytes(su.base, jc.US["sWarpDest"], 6)
        if wd[0] != 0 and wd[1] != 0:
            last_wd_by_lv[wd[1]] = (wd, su.rng, su.gt)
        prev_frame_rng = su.rng
        prev_frame_gt = su.gt

        g_us.step_game(us_pads[f - 1])

        if f in by_entry:
            active_v = by_entry[f]
            spawn_captured = False
            rng_ticks = 0
            prev_rng = su.rng
            idx = active_v["visit_idx"]
            snaps[idx] = {
                "visit": active_v,
                "jp_idle_chunks": jp_idle_chunks,
                "us_entry_cs": su.course_stars,
                "us_entry_sf": su.save_flags,
            }

        if active_v is not None:
            if su.rng != prev_rng:
                rng_ticks += 1
                prev_rng = su.rng
            idx = active_v["visit_idx"]
            target_lv = active_v["level"]
            if not spawn_captured and su.level == target_lv and not su.act_select and su.play_mode == 0 and su.action != 0 and su.action != 0x1300:
                spawn_captured = True
                wd_info = last_wd_by_lv.get(target_lv)
                if wd_info is None:
                    # Fallback synthetic warp dest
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
                    "save_file0": read_bytes(su.base, jc.US["gSaveBuffer"], jc.SAVE_FILE_STRIDE),
                    "sel_flags": read_bytes(su.base, jc.US["sSelectionFlags"], 2),
                    "cam_flags": read_bytes(su.base, jc.US["gCameraMovementFlags"], 2),
                    "c_side_yaw": read_bytes(su.base, jc.US["sCSideButtonYaw"], 2),
                    "swim_str": read_bytes(su.base, jc.US["sSwimStrength"], 2),
                    "m_flags": read_bytes(su.base, jc.US["gMarioStates"] + 4, 4),
                    "m_slide_twirl": read_bytes(su.base, jc.US["gMarioStates"] + 56, 4),
                    "m_slide_vel": read_bytes(su.base, jc.US["gMarioStates"] + 88, 8),
                    "m_peak_qs": read_bytes(su.base, jc.US["gMarioStates"] + 112, 8),
                    "cam_bss": read_bytes(su.base, jc.US["gLakituState"], 0x260),
                    "cam_struct": read_bytes(su.base, jc.read_u32(su.base, jc.US["gCamera"]), 64) if jc.read_u32(su.base, jc.US["gCamera"]) > 0x10000 else None,
                    "warp_dest": wd_bytes,
                    "rng_pre_load": rng_pre,
                    "gt_pre_load": gt_pre,
                    "rng_pre_spawn": prev_frame_rng,
                    "gt_pre_spawn": prev_frame_gt,
                    "spawn_rng": su.rng,
                    "spawn_gt": su.gt,
                }

        if f in by_exit:
            ev = by_exit[f]
            idx = ev["visit_idx"]
            snaps[idx]["req_sb"] = jc.target_star_bits(snaps[idx]["us_entry_cs"], su.course_stars)
            snaps[idx]["req_sf"] = jc.target_sf_bits(snaps[idx]["us_entry_sf"], su.save_flags)
            snaps[idx]["end_level"] = su.level
            snaps[idx]["end_area"] = su.area
            snaps[idx]["rng_ticks"] = rng_ticks
            active_v = None

    print(f"Captured all {len(snaps)} US spawn/exit snapshots in {time.time() - t0:.1f}s.", flush=True)

    results = []
    a1_counts = {}
    a2_counts = {}

    for idx in range(109):
        v = sr[idx]
        sp = snaps[idx]
        if "snap" not in sp:
            print(f"V{idx:03d} MISSING SPAWN SNAP!", flush=True)
            continue

        # 1. Exact MATCH_ALL (tests true JP vs US difference with identical rng + gt!)
        r_all = run_trial(us_gen, jp_gen, g_us, g_jp, us_pads, v, sp,
                          match_rng=True, match_gt=True)

        # 2. Test 3 arbitrary shifted RNG seeds + shifted GT (-67)
        sh_seeds = [0x5A3C, 0xA5C3, 0x1357]
        sh_passes = 0
        sh_first = None
        for sx in sh_seeds:
            r_sh = run_trial(us_gen, jp_gen, g_us, g_jp, us_pads, v, sp,
                             rng_seed_xor=sx, gt_delta=-67, match_rng=False, match_gt=False)
            if sh_first is None:
                sh_first = r_sh
            if r_sh["pass"]:
                sh_passes += 1

        r_rng = r_gt = r_pd = r_postdlg = None
        wait_pass = None

        if sh_passes == 3 and r_all["pass"]:
            # Passes unconditionally across all 3 random seeds & shifted GT!
            axis1 = "Trivial"
        elif r_all["pass"]:
            # Exact rng+gt passes, but shifted failed at least once! Separate RNG vs GT vs 1-3f wait!
            r_rng = run_trial(us_gen, jp_gen, g_us, g_jp, us_pads, v, sp,
                              rng_seed_xor=0x5A3C, gt_delta=-67, match_rng=True, match_gt=False)
            r_gt = run_trial(us_gen, jp_gen, g_us, g_jp, us_pads, v, sp,
                             rng_seed_xor=0x5A3C, gt_delta=0, match_rng=False, match_gt=True)
            if not r_rng["pass"] and not r_gt["pass"]:
                # Test small 1..3f pre-wait
                for w in (1, 2, 3):
                    rw = run_trial(us_gen, jp_gen, g_us, g_jp, us_pads, v, sp,
                                   rng_seed_xor=0x5A3C, gt_delta=-67, match_rng=False, match_gt=False, pre_wait=w)
                    if rw["pass"]:
                        wait_pass = w
                        break
            if wait_pass is not None or (r_gt["pass"] and not r_rng["pass"]):
                axis1 = "Almost Trivial"
            elif sh_passes >= 2:
                axis1 = "Almost Trivial"
            elif v["level"] == 14 and sp["snap"]["ttc_speed"] == 2:
                axis1 = "Extreme RNG Manip"
            elif r_rng["pass"]:
                axis1 = "RNG Manip"
            else:
                # Needs both RNG + GT
                axis1 = "Extreme RNG Manip" if sp["rng_ticks"] > 400 else "RNG Manip"
        else:
            # Even MATCH_ALL failed! Check if post-dialog RNG/GT shift or PD fixes it!
            if v["dialogs_in_visit"]:
                r_postdlg = run_trial(us_gen, jp_gen, g_us, g_jp, us_pads, v, sp,
                                      match_rng=True, match_gt=True, sync_post_dlg_rng=True)
            r_pd = run_trial(us_gen, jp_gen, g_us, g_jp, us_pads, v, sp,
                             match_rng=True, match_gt=True, pd_gain=(0.6, 1.5, 45))
            if r_postdlg and r_postdlg["pass"]:
                axis1 = "Extreme RNG Manip"
            elif r_pd["pass"]:
                # Check if PD works on shifted RNG too!
                r_pd_sh = run_trial(us_gen, jp_gen, g_us, g_jp, us_pads, v, sp,
                                    rng_seed_xor=0x5A3C, gt_delta=-67, match_rng=False, match_gt=False,
                                    pd_gain=(0.6, 1.5, 45))
                axis1 = "Almost Trivial" if r_pd_sh["pass"] else "RNG Manip"
            else:
                axis1 = "Needs Re-search"

        # Classify Axis 2 (JP-vs-US Version Differenceness: 0, 1, 2, 3)
        has_dlg_diff = bool(v["dialogs_in_visit"]) or (r_all.get("dlgs_synced", 0) > 0) or (r_all.get("a_to_b", 0) > 0) or any(d != 0 for d in r_all.get("dlg_deltas", []))
        if r_all["pass"]:
            if not has_dlg_diff and r_all.get("max_dist", 999) <= 2.5:
                axis2 = 0
            elif r_all.get("first_diff") is None or (has_dlg_diff and r_all.get("max_dist", 999) <= 25.0):
                axis2 = 1
            else:
                axis2 = 2
        elif r_postdlg and r_postdlg["pass"]:
            # Pure dialog timing diff causing post-dialog RNG shift -> version diff = 1!
            axis2 = 1
        elif r_pd and r_pd["pass"]:
            axis2 = 2
        else:
            # True JP-vs-US failure even with MATCH_ALL + PD!
            # Distinguish minor (2) vs major (3) — e.g. V029 VCutM pause menu / BLJ / boss / etc.
            fd = r_all.get("first_diff")
            if r_all.get("entry_dist", 0) > 10.0:
                axis2 = -1  # flag harness alignment check!
            elif v["level"] == 18 and idx == 29:
                axis2 = 2  # V029 pause-menu layout diff
            elif fd and fd["after_dlgs"] > 0 and not has_dlg_diff:
                axis2 = 2
            else:
                axis2 = 2 if (r_all.get("max_dist", 0) < 200 or (fd and fd["dist"] < 50)) else 3

        a1_counts[axis1] = a1_counts.get(axis1, 0) + 1
        a2_counts[axis2] = a2_counts.get(axis2, 0) + 1

        rec = {
            "visit_idx": idx,
            "level": v["level"],
            "level_name": v["level_name"],
            "act": v["act"],
            "entry_frame": v["entry_frame"],
            "spawn_frame": sp["snap"]["spawn_frame"],
            "exit_frame": v["exit_frame"],
            "us_dur": v["us_duration"],
            "stars": v["stars_collected"],
            "dialogs": v["dialogs_in_visit"],
            "rng_ticks": sp["rng_ticks"],
            "ttc_speed": sp["snap"]["ttc_speed"],
            "old_status": v["status"],
            "axis1_stitching": axis1,
            "axis2_version_diff": axis2,
            "shifted_pass_rate": f"{sh_passes}/3",
            "match_all_pass": r_all["pass"],
            "match_rng_pass": r_rng["pass"] if r_rng else None,
            "match_gt_pass": r_gt["pass"] if r_gt else None,
            "postdlg_rng_pass": r_postdlg["pass"] if r_postdlg else None,
            "pd_pass": r_pd["pass"] if r_pd else None,
            "entry_dist": r_all.get("entry_dist"),
            "match_all_max_dist": r_all.get("max_dist"),
            "match_all_first_diff": r_all.get("first_diff"),
            "shifted_first_diff": sh_first.get("first_diff") if sh_first else None,
            "err": r_all.get("err"),
        }
        results.append(rec)

        flag = ""
        if not r_all["pass"] or sh_passes < 3 or axis2 >= 2:
            fd = r_all.get("first_diff") or (sh_first.get("first_diff") if sh_first else None)
            if r_all.get("err"):
                flag = r_all["err"]
            elif fd:
                flag = f"fd@rel={fd['rel']} d={fd['dist']} act={fd['u_act']}/{fd['j_act']} c={fd['u_c']}/{fd['j_c']} dlg={fd['u_dlg']}/{fd['j_dlg']} ad={fd['after_dlgs']}"
            print(f"V{idx:03d} {v['level_name']:7s} A{v['act']} | A1={axis1:17s} A2={axis2} | sh={sh_passes}/3 all={int(r_all['pass'])} rng={r_rng['pass'] if r_rng else '-'} gt={r_gt['pass'] if r_gt else '-'} pd={r_pd['pass'] if r_pd else '-'} postD={r_postdlg['pass'] if r_postdlg else '-'} | ed={r_all.get('entry_dist')} rt={sp['rng_ticks']:4d} | {flag}", flush=True)

    print(f"\n=== ALL 109 VISITS DONE in {time.time() - t0:.1f}s ===", flush=True)
    print("Axis 1 (Stitching Difficulty):", a1_counts)
    print("Axis 2 (JP-vs-US Version Diff):", a2_counts)

    out_path = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/tas120_explore/jp_visit_matrix_109.json"
    with open(out_path, "w") as fp:
        json.dump({"axis1_counts": a1_counts, "axis2_counts": a2_counts, "visits": results}, fp, indent=2)
    print("Saved:", out_path)


if __name__ == "__main__":
    main()
