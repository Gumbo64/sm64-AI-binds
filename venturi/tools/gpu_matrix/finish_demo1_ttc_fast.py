#!/usr/bin/env python3
"""Finish Demo 1 Steps 2 & 3 starting from already-verified `step1_wmotr.m64` (1,180f WMotR:S1 PASS!).

Ensures WMotR -> TTC enters on `ttc_speed == 1` (FAST) so `V100 TTC:S3` (`312f`, FAST=1)
autosplices straight onto JP via Drop-1 `--guide-m64 7310M --guide-rom baserom.us.z64`!
"""
import json
import os
import sys

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools")
from gpu_matrix import ensure_paths
ensure_paths()
import jp_core
from gpu_matrix.run_reorg_demos import (
    CHAIN_DIR,
    HUB_MATRIX_DIR,
    advance_to_course_control,
    make_focused_visit_atlas,
    run_guided_autosplice,
    trim_m64_to_frame,
    verify_star_visit_frame0,
)
from gpu_matrix.solve_hub_edges import fix_jp_m64_header, verify_edge_frame0
from gpu_matrix.state_hash import save_snapshot, load_snapshot


def speedup_wmotr_to_ttc_fast1(base_edge_m64: str, s1_m64: str, out_m64: str):
    """Speedup WMotR->TTC from +319f clock touch down to <= +276f (hits FAST=1 automatically!)
    using atlas_search --mode speedup (or camera-yaw-compensated wait to +385f if needed)."""
    import subprocess
    from gpu_matrix.run_reorg_demos import ATLAS_BIN, JP_ROM
    _hs, s1_pads = jp_core.load_m64(s1_m64)
    n1 = len(s1_pads)

    work = os.path.join(HUB_MATRIX_DIR, "3f_wmotr_to_ttc_fast")
    atlas_path = os.path.join(work, "atlas.json")
    sp_dir = os.path.join(work, "speedup_fast1")
    sp_m64 = os.path.join(work, "best_fast1.m64")
    # Reuse already-completed best_fast1.m64 (427f!) and camera-yaw-compensate wait into FAST(1)
    hdr, edge_pads = jp_core.load_m64(sp_m64 if os.path.exists(sp_m64) else base_edge_m64)
    gen = jp_core.SM64GameGenerator.from_file(jp_core.JP_ROM)
    g = gen.create_game()
    sj = jp_core.FastState(g, jp_core.JP)
    idle_f = None
    orig_yaws = []
    for i, p in enumerate(edge_pads):
        if idle_f is not None:
            orig_yaws.append(sj.lakitu_yaw)
        g.step_game(p)
        if i >= n1 and sj.level == 6 and sj.area == 2 and sj.action == jp_core.ACT_IDLE and idle_f is None:
            idle_f = i
            snap_idle = save_snapshot(g)
    tail = edge_pads[idle_f + 1 :]
    neutral = jp_core.NEUTRAL_PAD
    for wait in range(50, 140, 2):
        load_snapshot(g, snap_idle)
        for _ in range(wait):
            g.step_game(neutral)
        out_pads = list(edge_pads[: idle_f + 1]) + [neutral] * wait
        entered_f = None
        for k, p in enumerate(tail):
            dyaw = (sj.lakitu_yaw - orig_yaws[k]) & 0xFFFF if k < len(orig_yaws) else 0
            tp = jp_core.turned_pad(p, dyaw) if sj.level == 6 and sj.action != 0x1300 else p
            g.step_game(tp)
            out_pads.append(tp)
            if sj.level == 14 and sj.area == 1:
                entered_f = len(out_pads) - 1
                break
        if entered_f is not None:
            spd = jp_core.read_i16(sj.base, jp_core.JP["gTTCSpeedSetting"])
            if spd == 1:
                jp_core.save_m64(out_m64, hdr, out_pads)
                fix_jp_m64_header(out_m64)
                print(f"  Camera-compensated wait={wait}f hit FAST(1)! edge={entered_f - n1}f", flush=True)
                return entered_f - n1, wait
    raise RuntimeError("Could not hit TTC FAST(1)")


def main():
    demo_dir = os.path.join(HUB_MATRIX_DIR, "demo1_3f_reorg")
    v099_ckpt = os.path.join(CHAIN_DIR, "v099.m64")
    s1_m64 = os.path.join(demo_dir, "step1_wmotr.m64")
    e2_base = os.path.join(HUB_MATRIX_DIR, "3f_wmotr_to_ttc_fast/best.m64")
    e2_fast = os.path.join(demo_dir, "step2_wmotr_to_ttc_fast1.m64")

    edge_f, delta = speedup_wmotr_to_ttc_fast1(e2_base, s1_m64, e2_fast)
    v_e2 = verify_edge_frame0(e2_fast, s1_m64, 14, 1)
    print(f"[Demo 1] Step 2 FAST(1) verified: {v_e2}", flush=True)
    assert v_e2["passed"] and v_e2["dst_state"]["ttc_speed"] == 1

    e2_ctrl = os.path.join(demo_dir, "step2_in_ttc_fast1.m64")
    n_e2, pos_e2 = advance_to_course_control(e2_fast, e2_ctrl, target_level=14, target_act=1, trim_end=v_e2["dst_state"]["frame"])
    print(f"[Demo 1] Step 2 first_ctrl f={n_e2} pos={pos_e2}", flush=True)

    # Step 3: Autosplice V100 TTC:S3 (7310M u=119727..120038, 312f, FAST=1!) onto JP!
    a_ttc = make_focused_visit_atlas(
        os.path.join(demo_dir, "atlas_ttc_s3_fast.json"),
        "Course_TTC", exit_level=6, exit_area=2,
        weights={"Star::Collect": 100.0, "Mission::ReachStar": 80.0, "Platform::Ride": 30.0},
        keep_red_coins=False,
    )
    m64_s3, log_s3 = run_guided_autosplice(
        demo_dir, "step3_ttc_s3_fast_raw", e2_ctrl,
        guide_from=119727, guide_to=120042,
        trial_goal="stars:96@6.2", minutes=0.75,
        atlas_path=a_ttc,
    )
    print(f"[Demo 1] Step 3 (TTC:S3 FAST=1) log:\n{log_s3}", flush=True)
    v_s3 = verify_star_visit_frame0(m64_s3, s1_m64, expected_star_gain=1, expected_exit_level=6, expected_exit_area=2, course_idx=13, expected_star_bit=0x04)
    print(f"[Demo 1] Step 3 (TTC:S3) verified: {v_s3}", flush=True)
    if not v_s3["passed"]:
        sys.exit(1)

    final_m64 = os.path.join(demo_dir, "demo1_3f_reorg_verified.m64")
    trim_m64_to_frame(m64_s3, final_m64, v_s3["exit_state"]["frame"])

    _h99, p99 = jp_core.load_m64(v099_ckpt)
    _hs1, ps1 = jp_core.load_m64(s1_m64)
    out = {
        "demo": "Demo 1: 3F Clock-Room Reorder (RR -> WMotR:S1 -> TTC:S3 FAST=1)",
        "passed": True,
        "final_m64": final_m64,
        "seed_ckpt": v099_ckpt,
        "seed_frames": len(p99),
        "final_frames": v_s3["exit_state"]["frame"],
        "reorg_2star_frames": v_s3["exit_state"]["frame"] - len(p99),
        "us_7310m_2star_frames": 2129,
        "step0_1_rr_to_wmotr_plus_s1_f": len(ps1) - len(p99),
        "step1_wmotr_s1_course_f": 1180,
        "step2_wmotr_to_ttc_fast1_f": edge_f,
        "step2_ttc_speed": 1,
        "step3_ttc_s3_plus_hub_f": v_s3["exit_state"]["segment_frames"],
        "step3_ttc_s3_course_f": v_s3["exit_state"]["frame"] - v_e2["dst_state"]["frame"],
        "step3_log": log_s3,
        "final_exit_state": v_s3["exit_state"],
    }
    with open(os.path.join(demo_dir, "demo1_result.json"), "w") as f:
        json.dump(out, f, indent=2)
    print("DEMO 1 FULL SUCCESS:", json.dumps({k: v for k, v in out.items() if "log" not in k}, indent=2), flush=True)


if __name__ == "__main__":
    main()
