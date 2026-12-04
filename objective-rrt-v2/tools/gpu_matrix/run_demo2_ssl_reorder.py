#!/usr/bin/env python3
"""Demo 2: Intra-Course Reorder + Free 0f (RNG, GT) Dial on SSL (`V058:S2 -> V056:S3` before `V057 100c`)
via Drop-1 `--mode speedup --guide-m64 7310M --guide-rom baserom.us.z64`!

Starts continuously from exact JP `tools/jp_port/chain/v054.m64` (102,189f, L6A3 after SSL:S1, 59*).
In 7310M: V055(S5) -> V056(S3, 476f) -> V057(100c+S6, Pure RNG) -> V058(S2, 325f).
Here we pull V058(S2, 325f) AHEAD of V056(S3, 476f) & V057(100c+S6) using Drop-1 `--guide-m64`
cross-game autosplicing on baserom.jp.z64, beating/matching US 7310M while generating a brand-new
0f-cost (gRandomSeed16, gGlobalTimer % 64) state right before V057 SSL:100c+S6!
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
    demo_dir = os.path.join(HUB_MATRIX_DIR, "demo2_ssl_reorder")
    os.makedirs(demo_dir, exist_ok=True)
    v054_ckpt = os.path.join(CHAIN_DIR, "v054.m64")
    _h54, p54 = jp_core.load_m64(v054_ckpt)

    # Step 0: Re-enter SSL (L8A1) from v054.m64 (same-course hub re-entry)
    e0 = solve_single_edge({
        "name": "demo2_ssl_enter1",
        "src_area": 3,
        "dst_level": 8,
        "dst_area": 1,
        "seed_m64": v054_ckpt,
        "weights": {"Painting::Enter": 90.0},
    }, explore_min=0.35, speedup_min=0.30)
    print(f"[Demo 2 SSL] Enter SSL #1: {e0.get('best_frames_to_course')}f passed={e0.get('verify', {}).get('passed')}", flush=True)
    if not e0.get("verify", {}).get("passed"):
        sys.exit(1)

    in_ssl1 = os.path.join(demo_dir, "step0_in_ssl1.m64")
    n1, pos1 = advance_to_course_control(e0["best_m64"], in_ssl1, target_level=8, target_act=2, trim_end=e0["verify"]["dst_state"]["frame"])
    print(f"[Demo 2 SSL] SSL #1 first_ctrl f={n1} pos={pos1}", flush=True)

    # Step 1: Autosplice V058 SSL:S2 (Shining Atop the Pyramid, 7310M u=73804..74128, 325f!) FIRST! (59* -> 60* @ L6A3, bit 0x02)
    a_ssl_s2 = make_focused_visit_atlas(
        os.path.join(demo_dir, "atlas_ssl_s2.json"),
        "Course_SSL", exit_level=6, exit_area=3,
        weights={"Star::Collect": 100.0, "Mission::ReachStar": 85.0},
        keep_red_coins=False,
    )
    m64_s1, log_s1 = run_guided_autosplice(
        demo_dir, "step1_ssl_s2_raw", in_ssl1,
        guide_from=73804, guide_to=74132,
        trial_goal="stars:60@6.3", minutes=0.70,
        atlas_path=a_ssl_s2,
    )
    print(f"[Demo 2 SSL] Step 1 (SSL:S2) log:\n{log_s1}", flush=True)
    v_s1 = verify_star_visit_frame0(m64_s1, v054_ckpt, expected_star_gain=1, expected_exit_level=6, expected_exit_area=3, course_idx=7, expected_star_bit=0x02)
    print(f"[Demo 2 SSL] Step 1 (SSL:S2 FIRST) verified: {v_s1}", flush=True)
    if not v_s1["passed"]:
        sys.exit(1)

    s1_trim = os.path.join(demo_dir, "step1_ssl_s2.m64")
    trim_m64_to_frame(m64_s1, s1_trim, v_s1["exit_state"]["frame"])

    # Step 2: Re-enter SSL (L8A1) from SSL:S2 exit
    e2 = solve_single_edge({
        "name": "demo2_ssl_enter2",
        "src_area": 3,
        "dst_level": 8,
        "dst_area": 1,
        "seed_m64": s1_trim,
        "weights": {"Painting::Enter": 90.0},
    }, explore_min=0.35, speedup_min=0.30)
    print(f"[Demo 2 SSL] Enter SSL #2: {e2.get('best_frames_to_course')}f passed={e2.get('verify', {}).get('passed')}", flush=True)
    if not e2.get("verify", {}).get("passed"):
        sys.exit(1)

    in_ssl2 = os.path.join(demo_dir, "step2_in_ssl2.m64")
    n2, pos2 = advance_to_course_control(e2["best_m64"], in_ssl2, target_level=8, target_act=2, trim_end=e2["verify"]["dst_state"]["frame"])
    print(f"[Demo 2 SSL] SSL #2 first_ctrl f={n2} pos={pos2}", flush=True)

    # Step 3: Autosplice V056 SSL:S3 (Inside Ancient Pyramid, 7310M u=70545..71020, 476f) SECOND! (60* -> 61* @ L6A3, bit 0x04)
    # Include Course_SSL AND Course_SSL_Pyramid in atlas!
    base = json.load(open("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/oss2/atlases/star120_jp.json"))
    stages = []
    for ch in base["atlas"]["children"]:
        if ch.get("name") in ("Course_SSL", "Course_SSL_Pyramid"):
            st = json.loads(json.dumps(ch))
            p = st.setdefault("params", {})
            p.pop("directive_rules", None)
            p["key_coins"] = False
            p["key_coin_pareto"] = False
            p["key_red_coins"] = False
            p["stage_bonus"] = 50 if ch["name"] == "Course_SSL_Pyramid" else 30
            p["directive_weights"] = {"WarpHole::Enter": 75.0, "Star::Collect": 100.0, "Mission::ReachStar": 85.0}
            stages.append(st)
    stages.append({"kind": "Stage", "name": "HubExit_6_3", "params": {"level": 6, "area": 3, "grid_log2": 9, "y_grid_log2": 9, "stage_bonus": 120}, "children": []})
    a_ssl_s3_path = os.path.join(demo_dir, "atlas_ssl_s3.json")
    with open(a_ssl_s3_path, "w") as f:
        json.dump({
            "name": "focused_ssl_s3", "version": "jp",
            "config": {
                "tech": "all",
                "tech_explore": "all,-movement,hyperwalk,blj,safeland,fastexit,bljany",
                "exclude_directives": ["Sign::Read", "OneUp::Collect", "OneUpTrigger::Touch", "Mario::Wait", "Npc::Talk"],
                "near_star_boost": [40.0, 18.0],
                "directive_weights": {"Star::Collect": 100.0, "Mission::ReachStar": 85.0, "WarpHole::Enter": 75.0, "RedCoin::Next": 0.0, "Coins::ClusterTour": 0.0, "Coins::Reach100": 0.0},
            },
            "atlas": {"kind": "Root", "name": "Root_SSL_S3", "params": {"grid_log2": 10, "key_course_stars": True}, "children": stages},
        }, f, indent=2)

    m64_s2, log_s2 = run_guided_autosplice(
        demo_dir, "step3_ssl_s3_raw", in_ssl2,
        guide_from=70545, guide_to=71024,
        trial_goal="stars:61@6.3", minutes=0.75,
        atlas_path=a_ssl_s3_path,
    )
    print(f"[Demo 2 SSL] Step 3 (SSL:S3) log:\n{log_s2}", flush=True)
    v_s2 = verify_star_visit_frame0(m64_s2, s1_trim, expected_star_gain=1, expected_exit_level=6, expected_exit_area=3, course_idx=7, expected_star_bit=0x04)
    print(f"[Demo 2 SSL] Step 3 (SSL:S3 SECOND) verified: {v_s2}", flush=True)
    if not v_s2["passed"]:
        sys.exit(1)

    final_m64 = os.path.join(demo_dir, "demo2_ssl_reorder_verified.m64")
    trim_m64_to_frame(m64_s2, final_m64, v_s2["exit_state"]["frame"])

    # Compare exit (RNG, GT) against original chain/v056.m64 (which feeds V057 SSL:100c+S6!)
    _h56, p56 = jp_core.load_m64(os.path.join(CHAIN_DIR, "v056.m64"))
    gen = jp_core.SM64GameGenerator.from_file(jp_core.JP_ROM)
    g = gen.create_game()
    sj = jp_core.FastState(g, jp_core.JP)
    for p in p56:
        g.step_game(p)
    orig_v056_rng = f"0x{sj.rng:04x}"
    orig_v056_gt = sj.gt

    new_rng_int = int(v_s2["exit_state"]["rng"], 16)
    rng_shift = int((RNG_INDEX[new_rng_int] - RNG_INDEX[sj.rng]) % RNG_CYCLE_LEN)
    gt_shift = (v_s2["exit_state"]["gt"] - orig_v056_gt) % 64

    total_reorg_f = v_s2["exit_state"]["frame"] - len(p54)
    # US 7310M baseline for V056 (hub 247 + 476) + V058 (hub 247 + 325) = 1,295f!
    res = {
        "demo": "Demo 2: SSL Intra-Course Reorder (V058:S2 -> V056:S3 before V057 100c)",
        "passed": True,
        "final_m64": final_m64,
        "seed_ckpt": v054_ckpt,
        "seed_frames": len(p54),
        "final_frames": v_s2["exit_state"]["frame"],
        "reorg_2star_frames": total_reorg_f,
        "us_7310m_2star_frames": 1295,
        "delta_vs_7310m_f": total_reorg_f - 1295,
        "step1_ssl_s2_total_f": v_s1["exit_state"]["segment_frames"],
        "step1_ssl_s2_course_f": v_s1["exit_state"]["frame"] - e0["verify"]["dst_state"]["frame"],
        "step3_ssl_s3_total_f": v_s2["exit_state"]["segment_frames"],
        "step3_ssl_s3_course_f": v_s2["exit_state"]["frame"] - e2["verify"]["dst_state"]["frame"],
        "orig_pre_v057_rng": orig_v056_rng,
        "reorg_pre_v057_rng": v_s2["exit_state"]["rng"],
        "rng_index_shift_0f": rng_shift,
        "gt_mod64_shift_0f": gt_shift,
        "final_exit_state": v_s2["exit_state"],
        "step1_log": log_s1,
        "step3_log": log_s2,
    }
    with open(os.path.join(demo_dir, "demo2_result.json"), "w") as f:
        json.dump(res, f, indent=2)
    print("DEMO 2 SSL SUCCESS:", json.dumps({k: v for k, v in res.items() if "log" not in k}, indent=2), flush=True)


if __name__ == "__main__":
    main()
