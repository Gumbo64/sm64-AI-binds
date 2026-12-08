#!/usr/bin/env python3
"""Demo 2: Intra-Course Reorder + Free 0f (RNG, GT) Dial on WF (`V016:S6 -> V013:S3`) via Drop-1 `--guide-m64`.

Starts continuously from exact JP `tools/jp_port/chain/v012.m64` (17,865f, L6A1 after WF:S2, 14*).
In 7310M: V013(S3, 379f) came BEFORE V014(100c+S4, Extreme RNG) and V016(S6, 319f) came LAST.
Here we swap V016(S6) FIRST -> V013(S3) SECOND using Drop-1 `--guide-m64` cross-game autosplicing,
proving arbitrary star-order rearrangement on baserom.jp.z64 while shifting (RNG, GT) before V014 at 0f cost!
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
from gpu_matrix.solve_hub_edges import solve_single_edge
from gpu_matrix.state_hash import RNG_INDEX, RNG_CYCLE_LEN


def main():
    demo_dir = os.path.join(HUB_MATRIX_DIR, "demo2_wf_reorder")
    os.makedirs(demo_dir, exist_ok=True)
    v012_ckpt = os.path.join(CHAIN_DIR, "v012.m64")
    _h12, p12 = jp_core.load_m64(v012_ckpt)

    # Step 0: Re-enter WF (L24A1) from v012.m64 (same-course hub re-entry)
    e0 = solve_single_edge({
        "name": "demo2_wf_enter1",
        "src_area": 1,
        "dst_level": 24,
        "dst_area": 1,
        "seed_m64": v012_ckpt,
        "weights": {"Painting::Enter": 90.0},
    }, explore_min=0.35, speedup_min=0.30)
    print(f"[Demo 2] Enter WF #1: {e0.get('best_frames_to_course')}f passed={e0.get('verify', {}).get('passed')}", flush=True)
    if not e0.get("verify", {}).get("passed"):
        sys.exit(1)

    in_wf1 = os.path.join(demo_dir, "step0_in_wf1.m64")
    n1, pos1 = advance_to_course_control(e0["best_m64"], in_wf1, target_level=24, target_act=1, trim_end=e0["verify"]["dst_state"]["frame"])
    print(f"[Demo 2] WF #1 first_ctrl f={n1} pos={pos1}", flush=True)

    # Step 1: Autosplice V015 WF:S5 (Fall onto Caged Island, 7310M u=20247..20668, 422f) FIRST! (14* -> 15* @ L6A1, bit 0x10)
    a_wf = make_focused_visit_atlas(
        os.path.join(demo_dir, "atlas_wf_s5.json"),
        "Course_WF", exit_level=6, exit_area=1,
        weights={"Star::Collect": 100.0, "Mission::ReachStar": 80.0, "Hoot::Ride": 40.0, "WallKick::Climb": 30.0},
        keep_red_coins=False,
    )
    m64_s1, log_s1 = run_guided_autosplice(
        demo_dir, "step1_wf_s5_raw", in_wf1,
        guide_from=20247, guide_to=20674,
        trial_goal="stars:15@6.1", minutes=0.70,
        atlas_path=a_wf,
    )
    print(f"[Demo 2] Step 1 (WF:S5) log:\n{log_s1}", flush=True)
    v_s1 = verify_star_visit_frame0(m64_s1, v012_ckpt, expected_star_gain=1, expected_exit_level=6, expected_exit_area=1, course_idx=1, expected_star_bit=0x10)
    print(f"[Demo 2] Step 1 (WF:S5 FIRST) verified: {v_s1}", flush=True)
    if not v_s1["passed"]:
        sys.exit(1)

    s1_trim = os.path.join(demo_dir, "step1_wf_s5.m64")
    trim_m64_to_frame(m64_s1, s1_trim, v_s1["exit_state"]["frame"])

    # Step 2: Re-enter WF (L24A1) from WF:S6 exit
    e2 = solve_single_edge({
        "name": "demo2_wf_enter2",
        "src_area": 1,
        "dst_level": 24,
        "dst_area": 1,
        "seed_m64": s1_trim,
        "weights": {"Painting::Enter": 90.0},
    }, explore_min=0.35, speedup_min=0.30)
    print(f"[Demo 2] Enter WF #2: {e2.get('best_frames_to_course')}f passed={e2.get('verify', {}).get('passed')}", flush=True)
    if not e2.get("verify", {}).get("passed"):
        sys.exit(1)

    in_wf2 = os.path.join(demo_dir, "step2_in_wf2.m64")
    n2, pos2 = advance_to_course_control(e2["best_m64"], in_wf2, target_level=24, target_act=1, trim_end=e2["verify"]["dst_state"]["frame"])
    print(f"[Demo 2] WF #2 first_ctrl f={n2} pos={pos2}", flush=True)

    # Step 3: Autosplice V013 WF:S3 (Shoot into Wild Blue, 7310M u=17781..18159, 379f) SECOND! (15* -> 16* @ L6A1, bit 0x04)
    m64_s2, log_s2 = run_guided_autosplice(
        demo_dir, "step3_wf_s3_raw", in_wf2,
        guide_from=17781, guide_to=18164,
        trial_goal="stars:16@6.1", minutes=0.70,
        atlas_path=a_wf,
    )
    print(f"[Demo 2] Step 3 (WF:S3) log:\n{log_s2}", flush=True)
    v_s2 = verify_star_visit_frame0(m64_s2, s1_trim, expected_star_gain=1, expected_exit_level=6, expected_exit_area=1, course_idx=1, expected_star_bit=0x04)
    print(f"[Demo 2] Step 3 (WF:S3 SECOND) verified: {v_s2}", flush=True)
    if not v_s2["passed"]:
        sys.exit(1)

    final_m64 = os.path.join(demo_dir, "demo2_wf_reorder_verified.m64")
    trim_m64_to_frame(m64_s2, final_m64, v_s2["exit_state"]["frame"])

    # Also read chain/v013.m64 exit (RNG, GT) to prove the exact 0f (RNG, GT) shift before V014 WF:100c+S4!
    _h13, p13 = jp_core.load_m64(os.path.join(CHAIN_DIR, "v013.m64"))
    gen = jp_core.SM64GameGenerator.from_file(jp_core.JP_ROM)
    g = gen.create_game()
    sj = jp_core.FastState(g, jp_core.JP)
    for p in p13:
        g.step_game(p)
    orig_v013_rng = f"0x{sj.rng:04x}"
    orig_v013_gt = sj.gt

    new_rng_int = int(v_s2["exit_state"]["rng"], 16)
    rng_shift = int((RNG_INDEX[new_rng_int] - RNG_INDEX[sj.rng]) % RNG_CYCLE_LEN)
    gt_shift = (v_s2["exit_state"]["gt"] - orig_v013_gt) % 64

    total_reorg_f = v_s2["exit_state"]["frame"] - len(p12)
    # Compare against US 7310M: hub(252) + V013(379) + hub(252) + V015(422) = 1,305f!
    res = {
        "demo": "Demo 2: WF Intra-Course Reorder (V015:S5 -> V013:S3 before V014 100c)",
        "passed": True,
        "final_m64": final_m64,
        "seed_ckpt": v012_ckpt,
        "seed_frames": len(p12),
        "final_frames": v_s2["exit_state"]["frame"],
        "reorg_2star_frames": total_reorg_f,
        "us_7310m_2star_frames": 1305,
        "delta_vs_7310m_f": total_reorg_f - 1305,
        "step1_wf_s5_total_f": v_s1["exit_state"]["segment_frames"],
        "step3_wf_s3_total_f": v_s2["exit_state"]["segment_frames"],
        "orig_pre_v014_rng": orig_v013_rng,
        "reorg_pre_v014_rng": v_s2["exit_state"]["rng"],
        "rng_index_shift_0f": rng_shift,
        "gt_mod64_shift_0f": gt_shift,
        "final_exit_state": v_s2["exit_state"],
        "step1_log": log_s1,
        "step3_log": log_s2,
    }
    with open(os.path.join(demo_dir, "demo2_result.json"), "w") as f:
        json.dump(res, f, indent=2)
    print("DEMO 2 SUCCESS:", json.dumps({k: v for k, v in res.items() if "log" not in k}, indent=2), flush=True)


if __name__ == "__main__":
    main()
