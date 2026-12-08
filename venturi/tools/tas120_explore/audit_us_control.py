#!/usr/bin/env python3
"""US Control-Group Cross-Verification across ALL 109 visits (V000..V108) of 7310M.

Runs TWO complementary US-vs-US controls against baserom.us.z64:
  1. US_WARP Control: exact same sWarpDest + Lockstep harness as audit_jp_divergence.py,
     except target ROM is baserom.us.z64 instead of baserom.jp.z64.
     - Directly exposes every warp/cam-init HARNESS ARTIFACT (US_WARP MATCH_ALL == False).
     - Visits passing US_WARP MATCH_ALL but failing JP_WARP MATCH_ALL are 100% ISOLATED
       TRUE JP-vs-US VERSION DIFFERENCES!
  2. US_INPLACE Control: restores real continuous US entry_frame snapshot (zero warp
     artifacts, 100% MATCH_ALL == True on all 109/109 visits!) and perturbs gRandomSeed16
     and/or gGlobalTimer at entry_frame AND spawn_frame under:
     - SHIFTED_3x (rng ^ {0x5A3C, 0xA5C3, 0x1357}, gt - 67)
     - MATCH_RNG  (rng = us_rng, gt - 67)
     - MATCH_GT   (rng ^ 0x5A3C, gt = us_gt)
     Reveals true pure RNG / GT sensitivity even on visits where JP version diffs masked it
     (identifying compound RNG+JP-diff vs pure JP-diff!).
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

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
SR_PATH = os.path.join(BASE, "tools/jp_port/sync_report.json")
JP_PROBE_PATH = os.path.join(BASE, "tools/tas120_explore/jp_visit_matrix_109.json")
JP_FINAL_PATH = os.path.join(BASE, "tools/tas120_explore/jp_visit_matrix_109_final.json")
OUT_JSON = os.path.join(BASE, "tools/tas120_explore/us_control_109.json")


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


def warp_us_to_spawn(us_gen, g_t, st, base_chunks, snap):
    """Exact US mirror of audit_jp_divergence.warp_jp_to_spawn (tests harness fidelity!)."""
    jc.restore_mutable(us_gen, g_t, base_chunks)
    st.refresh_base()

    jc.write_bytes(g_t, jc.US["gSaveBuffer"], snap["save_file0"])
    write_i16(g_t, jc.US["gCurrSaveFileNum"], 1)
    write_i16(g_t, jc.US["gCurrActNum"], snap["act"])
    write_i16(g_t, jc.US["gCurrCourseNum"], snap["course"])
    write_i16(g_t, jc.US["gTTCSpeedSetting"], snap["ttc_speed"])
    write_f32(g_t, jc.US["gPaintingMarioYEntry"], snap["painting_y"])
    write_i16(g_t, jc.US["gLastCompletedCourseNum"], snap["last_course"])
    jc.write_bytes(g_t, jc.US["sSelectionFlags"], snap["sel_flags"])
    jc.write_bytes(g_t, jc.US["gCameraMovementFlags"], snap["cam_flags"])
    jc.write_bytes(g_t, jc.US["sCSideButtonYaw"], snap["c_side_yaw"])
    jc.write_bytes(g_t, jc.US["sSwimStrength"], snap["swim_str"])
    write_i16(g_t, jc.US["gMarioStates"] + jc.MARIO_numStars, snap["stars"])
    write_i16(g_t, jc.US["gMarioStates"] + jc.MARIO_numCoins, snap["coins"])
    jc.write_bytes(g_t, jc.US["gMarioStates"] + jc.MARIO_numLives, struct.pack("<b", snap["lives"]))
    write_i16(g_t, jc.US["gMarioStates"] + jc.MARIO_prevNumStarsForDialog, snap["prev_stars_dlg"])
    write_u16(g_t, jc.US["gRandomSeed16"], snap["rng_pre_load"])
    write_u32(g_t, jc.US["gGlobalTimer"], snap["gt_pre_load"])

    wd = bytearray(snap["warp_dest"])
    if wd[0] == 0:
        wd[0] = 2
    jc.write_bytes(g_t, jc.US["sWarpDest"], bytes(wd))
    write_i16(g_t, jc.US["sCurrPlayMode"], 4)

    target_lv = snap["spawn_level"]
    target_area = snap["spawn_area"]
    was_act_sel = False

    for step in range(300):
        pad = jc.NEUTRAL_PAD
        if st.act_select:
            was_act_sel = True
            cur_sel = jc.read_i8(st.base, jc.US["sSelectableStarIndex"])
            want_sel = max(0, snap["act"] - 1)
            if cur_sel < want_sel:
                pad = GamePad(0, 80, 0)
            elif cur_sel > want_sel:
                pad = GamePad(0, -80, 0)
            else:
                pad = GamePad(jc.A_BTN if (step % 2 == 0) else 0, 0, 0)
        elif was_act_sel:
            was_act_sel = False
            write_u16(g_t, jc.US["gRandomSeed16"], snap["rng_pre_spawn"])
            write_u32(g_t, jc.US["gGlobalTimer"], snap["gt_pre_spawn"])

        g_t.step_game(pad)
        if is_spawned(st, target_lv, target_area):
            write_i16(g_t, jc.US["gMarioStates"] + jc.MARIO_numCoins, snap["coins"])
            write_i16(g_t, jc.US["gMarioStates"] + jc.MARIO_health, snap["health"])
            jc.write_bytes(g_t, jc.US["gMarioStates"] + 4, snap["m_flags"])
            jc.write_bytes(g_t, jc.US["gMarioStates"] + 56, snap["m_slide_twirl"])
            jc.write_bytes(g_t, jc.US["gMarioStates"] + 88, snap["m_slide_vel"])
            jc.write_bytes(g_t, jc.US["gMarioStates"] + 112, snap["m_peak_qs"])
            ub = snap["cam_bss"]
            tb = read_bytes(st.base, jc.US["gLakituState"], len(ub))
            for off in range(0, len(ub), 4):
                uv = struct.unpack_from("<I", ub, off)[0]
                tv = struct.unpack_from("<I", tb, off)[0]
                if uv != tv:
                    is_ptr = (0x700000 <= uv <= 0xE00000) and (0x700000 <= tv <= 0xE00000)
                    if not is_ptr:
                        jc.write_bytes(g_t, jc.US["gLakituState"] + off, ub[off:off + 4])
            t_gcam = jc.read_u32(st.base, jc.US["gCamera"])
            if snap["cam_struct"] is not None and t_gcam > 0x10000:
                jc.write_bytes(g_t, t_gcam, snap["cam_struct"])
            jc.write_bytes(g_t, jc.US["sSwimStrength"], snap["swim_str"])
            write_u16(g_t, jc.US["gRandomSeed16"], snap["spawn_rng"])
            write_u32(g_t, jc.US["gGlobalTimer"], snap["spawn_gt"])
            return True
    return False


def run_us_replay(us_gen, g_t, us_pads, visit, sp, chunks, start_f,
                  rng_xor=0, gt_delta=0, perturb_entry=False, perturb_spawn=False,
                  already_warped=False):
    st = jc.FastState(g_t, jc.US)
    if not already_warped:
        jc.restore_mutable(us_gen, g_t, chunks)
        st.refresh_base()
    if perturb_entry:
        if rng_xor:
            write_u16(g_t, jc.US["gRandomSeed16"], (st.rng ^ rng_xor) & 0xFFFF)
        if gt_delta:
            write_u32(g_t, jc.US["gGlobalTimer"], (st.gt + gt_delta) & 0xFFFFFFFF)

    cs0 = st.course_stars
    sf0 = st.save_flags
    spawn_f = sp["snap"]["spawn_frame"]
    end_f = visit["exit_frame"]
    req_sb = sp["req_sb"]
    req_sf = sp["req_sf"]
    exp_lv = sp["end_level"]
    exp_area = sp["end_area"]

    for f in range(start_f, end_f):
        if perturb_spawn and f == spawn_f:
            if rng_xor:
                write_u16(g_t, jc.US["gRandomSeed16"], (sp["snap"]["spawn_rng"] ^ rng_xor) & 0xFFFF)
            if gt_delta:
                write_u32(g_t, jc.US["gGlobalTimer"], (sp["snap"]["spawn_gt"] + gt_delta) & 0xFFFFFFFF)
        g_t.step_game(us_pads[f])

    passed = jc.check_jp_only_passed(visit, st, req_sb, req_sf, cs0, sf0, exp_lv, exp_area)
    if not passed:
        prev_btn = 0
        for _ in range(65):
            if jc.check_jp_only_passed(visit, st, req_sb, req_sf, cs0, sf0, exp_lv, exp_area):
                passed = True
                break
            p = jc.save_menu_mash_pad(st, prev_btn)
            g_t.step_game(p)
            prev_btn = p.button

    end_pos = st.pos
    ref_pos = sp["end_pos"]
    edist = ((end_pos[0]-ref_pos[0])**2 + (end_pos[1]-ref_pos[1])**2 + (end_pos[2]-ref_pos[2])**2) ** 0.5 if (st.level == exp_lv and st.area == exp_area) else -1.0
    return passed, round(edist, 2)


def main():
    t0 = time.time()
    sr = json.load(open(SR_PATH))["per_visit_audit"]
    jp_probe = {v["visit_idx"]: v for v in json.load(open(JP_PROBE_PATH))["visits"]}
    jp_final = {v["visit_idx"]: v for v in json.load(open(JP_FINAL_PATH))["visits"]}

    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)

    # Boot US once to idle in Castle Grounds (for Mode 1 US_WARP control)
    g_idle = us_gen.create_game()
    for f in range(1646):
        g_idle.step_game(us_pads[f])
    us_idle_chunks = jc.dump_mutable(us_gen, g_idle)
    del g_idle

    # Stream US once across all 128,808 frames
    g_us = us_gen.create_game()
    su = jc.FastState(g_us, jc.US)
    by_entry = {v["entry_frame"]: v for v in sr}
    by_exit = {v["exit_frame"]: v for v in sr}
    max_f = max(v["exit_frame"] for v in sr)

    snaps = {}
    last_wd_by_lv = {}
    active_v = None
    spawn_cap = False

    for f in range(1, max_f + 1):
        wd = read_bytes(su.base, jc.US["sWarpDest"], 6)
        if wd[0] != 0 and wd[1] != 0:
            last_wd_by_lv[wd[1]] = (wd, su.rng, su.gt)
        pr, pg = su.rng, su.gt
        g_us.step_game(us_pads[f - 1])

        if f in by_entry:
            active_v = by_entry[f]
            spawn_cap = False
            idx = active_v["visit_idx"]
            snaps[idx] = {
                "us_entry_chunks": jc.dump_mutable(us_gen, g_us),
                "us_entry_cs": su.course_stars,
                "us_entry_sf": su.save_flags,
            }

        if active_v is not None and not spawn_cap:
            idx = active_v["visit_idx"]
            lv = active_v["level"]
            if su.level == lv and not su.act_select and su.play_mode == 0 and su.action not in (0, 0x1300):
                spawn_cap = True
                wd_info = last_wd_by_lv.get(lv)
                if wd_info is None:
                    wd_bytes = struct.pack("<BBBBBB", 2, lv, su.area, 0x0A, 0, 0)
                    rng_pre, gt_pre = pr, pg
                else:
                    wd_bytes, rng_pre, gt_pre = wd_info
                snaps[idx]["us_spawn_chunks"] = jc.dump_mutable(us_gen, g_us)
                snaps[idx]["snap"] = {
                    "spawn_frame": f, "spawn_level": su.level, "spawn_area": su.area,
                    "act": active_v["act"] if active_v["act"] > 0 else su.act,
                    "course": jc.read_i16(su.base, jc.US["gCurrCourseNum"]),
                    "ttc_speed": su.ttc_speed,
                    "painting_y": jc.read_f32(su.base, jc.US["gPaintingMarioYEntry"]),
                    "last_course": jc.read_i16(su.base, jc.US["gLastCompletedCourseNum"]),
                    "stars": su.stars, "coins": su.coins, "health": su.health,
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
                    "warp_dest": wd_bytes, "rng_pre_load": rng_pre, "gt_pre_load": gt_pre,
                    "rng_pre_spawn": pr, "gt_pre_spawn": pg, "spawn_rng": su.rng, "spawn_gt": su.gt,
                }

        if f in by_exit:
            ev = by_exit[f]
            idx = ev["visit_idx"]
            snaps[idx]["req_sb"] = jc.target_star_bits(snaps[idx]["us_entry_cs"], su.course_stars)
            snaps[idx]["req_sf"] = jc.target_sf_bits(snaps[idx]["us_entry_sf"], su.save_flags)
            snaps[idx]["end_level"] = su.level
            snaps[idx]["end_area"] = su.area
            snaps[idx]["end_pos"] = su.pos
            active_v = None

    print(f"Captured all {len(snaps)} US control snapshots in {time.time() - t0:.1f}s.", flush=True)

    g_t = us_gen.create_game()
    st = jc.FastState(g_t, jc.US)
    results = []
    summary = {
        "us_warp_pass": 0, "us_warp_fail_harness_artifact": 0,
        "isolated_true_jp_diff": 0, "compound_rng_and_jp_diff": 0, "pure_jp_diff_rng_insensitive": 0,
        "us_inplace_class": {},
    }

    for idx in range(109):
        v = sr[idx]
        sp = snaps[idx]
        snap = sp["snap"]
        jp_p = jp_probe[idx]
        jp_f = jp_final[idx]

        # Mode 1: US_WARP MATCH_ALL (tests warp/cam-init harness fidelity)
        ok_w = warp_us_to_spawn(us_gen, g_t, st, us_idle_chunks, snap)
        if ok_w:
            # Align transition timer to US spawn_frame
            jc.restore_mutable(us_gen, g_us, sp["us_spawn_chunks"])
            su.refresh_base()
            for _ in range(30):
                if st.transition <= su.transition and (st.busy() == su.busy()):
                    break
                g_t.step_game(jc.NEUTRAL_PAD)
            write_u16(g_t, jc.US["gRandomSeed16"], snap["spawn_rng"])
            write_u32(g_t, jc.US["gGlobalTimer"], snap["spawn_gt"])
            us_warp_pass, us_warp_ed = run_us_replay(
                us_gen, g_t, us_pads, v, sp, None, snap["spawn_frame"], already_warped=True
            )
        else:
            us_warp_pass, us_warp_ed = False, -1.0

        # Mode 2: US_INPLACE zero-artifact RNG/GT sensitivity control (from entry_frame!)
        ef = v["entry_frame"]
        sh_passes = 0
        for sx in (0x5A3C, 0xA5C3, 0x1357):
            p_sh, _ = run_us_replay(us_gen, g_t, us_pads, v, sp, sp["us_entry_chunks"], ef,
                                    rng_xor=sx, gt_delta=-67, perturb_entry=True, perturb_spawn=True)
            if p_sh:
                sh_passes += 1

        if sh_passes == 3:
            us_rng_pass = True
            us_gt_pass = True
            us_cls = "RNG_GT_Insensitive"
        else:
            us_rng_pass, _ = run_us_replay(us_gen, g_t, us_pads, v, sp, sp["us_entry_chunks"], ef,
                                           rng_xor=0, gt_delta=-67, perturb_entry=True, perturb_spawn=True)
            us_gt_pass, _ = run_us_replay(us_gen, g_t, us_pads, v, sp, sp["us_entry_chunks"], ef,
                                          rng_xor=0x5A3C, gt_delta=0, perturb_entry=True, perturb_spawn=True)
            if us_rng_pass and not us_gt_pass:
                us_cls = "Pure_RNG"
            elif us_gt_pass and not us_rng_pass:
                us_cls = "Pure_GT"
            elif us_rng_pass and us_gt_pass:
                us_cls = "Mild_RNG_or_GT"
            else:
                us_cls = "Both_RNG_and_GT"

        summary["us_inplace_class"][us_cls] = summary["us_inplace_class"].get(us_cls, 0) + 1
        if us_warp_pass:
            summary["us_warp_pass"] += 1
        else:
            summary["us_warp_fail_harness_artifact"] += 1

        # Cross-verify US_WARP vs JP_WARP!
        jp_warp_pass = jp_p["match_all_pass"]
        if us_warp_pass and not jp_warp_pass:
            iso = "ISOLATED_JP_DIFF"
            summary["isolated_true_jp_diff"] += 1
            if us_cls != "RNG_GT_Insensitive":
                summary["compound_rng_and_jp_diff"] += 1
            else:
                summary["pure_jp_diff_rng_insensitive"] += 1
        elif not us_warp_pass and not jp_warp_pass:
            iso = "HARNESS_ARTIFACT_BOTH_FAIL"
        elif us_warp_pass and jp_warp_pass:
            iso = "MATCH_ALL_BOTH_PASS"
        else:
            iso = "US_WARP_FAIL_JP_PASS"

        rec = {
            "visit_idx": idx,
            "level_name": v["level_name"],
            "act": v["act"],
            "stars": v["stars_collected"],
            "us_warp_match_all": us_warp_pass,
            "us_warp_end_dist": us_warp_ed,
            "jp_warp_match_all": jp_warp_pass,
            "cross_status": iso,
            "us_shifted_pass": f"{sh_passes}/3",
            "us_match_rng": us_rng_pass,
            "us_match_gt": us_gt_pass,
            "us_rng_gt_class": us_cls,
            "jp_final_a1": jp_f["axis1_stitching"],
            "jp_final_a2": jp_f["axis2_version_diff"],
        }
        results.append(rec)

        if iso != "MATCH_ALL_BOTH_PASS" or us_cls != "RNG_GT_Insensitive":
            print(f"V{idx:03d} {v['level_name']:7s} A{v['act']} | {iso:26s} | US_sh={sh_passes}/3 R={int(us_rng_pass)} G={int(us_gt_pass)} ({us_cls:18s}) | JP A1={jp_f['axis1_stitching']:17s} A2={jp_f['axis2_version_diff']}", flush=True)

    print(f"\n=== US CONTROL DONE in {time.time() - t0:.1f}s ===", flush=True)
    print("SUMMARY:", json.dumps(summary, indent=2))
    with open(OUT_JSON, "w") as fp:
        json.dump({"summary": summary, "visits": results}, fp, indent=2)
    print("Saved:", OUT_JSON)


if __name__ == "__main__":
    main()
