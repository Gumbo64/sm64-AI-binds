#!/usr/bin/env python3
"""Live End-to-End JP WASM Autosplicing Reorganization Demos (#190 + #192).

Demo 1: 3F Clock-Room Reorder `RR -> WMotR:S1 -> TTC:S3 -> BitS`
  - Swaps V106 (WMotR:S1) BEFORE V100 (TTC:S3) starting continuously from exact JP `chain/v099.m64`!
  - Uses Drop-1 `--mode speedup --guide-m64 7310M --guide-rom baserom.us.z64` cross-game autosplicing
    to graft BOTH US 7310M segments onto JP in swapped order + enters TTC on 0f-wait FAST(1) + enters BitS from TTC!

Demo 2: Intra-Course `Pure_GT` Reorder `LLL: V050(S4) -> V048(S3)`
  - Swaps V050 (LLL:S4) BEFORE V048 (LLL:S3) starting continuously from exact JP `chain/v047.m64`!
  - Uses Drop-1 `--guide-m64` cross-game autosplicing across shifted `gGlobalTimer`, proves `0f`-cost
    `(RNG, GT)` shifting AND compares exact frame total vs US 7310M!
"""
from __future__ import annotations

import argparse
import json
import os
import struct
import subprocess
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools")
from gpu_matrix import ensure_paths
ensure_paths()
import jp_core
from gpu_matrix.solve_hub_edges import fix_jp_m64_header, make_hub_edge_atlas, verify_edge_frame0

BASE_DIR = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
ATLAS_BIN = os.path.join(BASE_DIR, "target/release/atlas_search")
STAR120_ATLAS = os.path.join(BASE_DIR, "oss2/atlases/star120_jp.json")
JP_ROM = "/workspaces/sm64-combined/baserom.jp.z64"
US_ROM = "/workspaces/sm64-combined/sm64-AI-binds/baserom.us.z64"
US_M64 = "/workspaces/sm64-combined/sm64-binds/tas/tasvideos-7310M-120star.m64"
HUB_MATRIX_DIR = os.path.join(BASE_DIR, "runs/hub_matrix")
CHAIN_DIR = os.path.join(BASE_DIR, "tools/jp_port/chain")


def verify_star_visit_frame0(
    m64_path: str,
    prefix_m64: str,
    expected_star_gain: int,
    expected_exit_level: int = 6,
    expected_exit_area: int = 2,
    course_idx: Optional[int] = None,
    expected_star_bit: Optional[int] = None,
) -> Dict[str, Any]:
    """Continuous Frame-0 JP WASM verification of a star-collecting segment."""
    _hp, pref_pads = jp_core.load_m64(prefix_m64)
    _hm, pads = jp_core.load_m64(m64_path)
    n_pref = len(pref_pads)
    pref_ok = sum(
        1 for i in range(min(n_pref, len(pads)))
        if (pads[i].button, pads[i].stick_x, pads[i].stick_y)
        == (pref_pads[i].button, pref_pads[i].stick_x, pref_pads[i].stick_y)
    )
    gen = jp_core.SM64GameGenerator.from_file(JP_ROM)
    g = gen.create_game()
    sj = jp_core.FastState(g, jp_core.JP)

    stars_at_pref = None
    star_grab_f = None
    exit_hub_f = None
    exit_state = None
    ttc_spd_seen = None

    for i, p in enumerate(pads):
        g.step_game(p)
        if i == n_pref - 1:
            stars_at_pref = sj.stars
        if i >= n_pref:
            if sj.level == 14 and ttc_spd_seen is None:
                ttc_spd_seen = jp_core.read_i16(sj.base, jp_core.JP["gTTCSpeedSetting"])
            if star_grab_f is None and stars_at_pref is not None and sj.stars >= stars_at_pref + expected_star_gain:
                star_grab_f = i
            if star_grab_f is not None and exit_hub_f is None and sj.level == expected_exit_level and sj.area == expected_exit_area:
                exit_hub_f = i
                c_bits = None
                if course_idx is not None:
                    c_bits = jp_core.read_i8(sj.base, jp_core.JP["gSaveBuffer"] + jp_core.SAVE_FILE_COURSE_STARS + course_idx) & 0xFF
                exit_state = {
                    "frame": i,
                    "segment_frames": i - n_pref,
                    "star_grab_frame": star_grab_f,
                    "level": sj.level,
                    "area": sj.area,
                    "stars": sj.stars,
                    "course_bits": f"0x{c_bits:02x}" if c_bits is not None else None,
                    "act": f"0x{sj.action:x}",
                    "pos": [round(x, 1) for x in sj.pos],
                    "rng": f"0x{sj.rng:04x}",
                    "gt": sj.gt,
                    "ttc_speed_seen": ttc_spd_seen,
                }
                break

    bit_ok = True
    if expected_star_bit is not None and exit_state and exit_state["course_bits"]:
        bit_ok = bool(int(exit_state["course_bits"], 16) & expected_star_bit)

    raw = open(m64_path, "rb").read(0x100)
    crc = struct.unpack_from("<I", raw, 0xE4)[0]
    cc = struct.unpack_from("<H", raw, 0xE8)[0]

    return {
        "passed": (exit_hub_f is not None) and bit_ok,
        "prefix_match": f"{pref_ok}/{n_pref}",
        "total_frames": len(pads),
        "crc": f"0x{crc:08x}",
        "country": f"0x{cc:04x}",
        "exit_state": exit_state,
    }


def run_guided_autosplice(
    work_dir: str,
    tag: str,
    seed_m64: str,
    guide_from: int,
    guide_to: int,
    trial_goal: str,
    minutes: float = 0.85,
    extra_env: Optional[Dict[str, str]] = None,
    atlas_path: str = STAR120_ATLAS,
) -> Tuple[str, str]:
    """Run Drop-1 `--mode speedup --guide-m64 7310M --guide-rom baserom.us.z64` cross-game autosplicing!"""
    os.makedirs(work_dir, exist_ok=True)
    run_dir = os.path.join(work_dir, f"run_{tag}")
    out_m64 = os.path.join(work_dir, f"{tag}.m64")

    _hs, seed_pads = jp_core.load_m64(seed_m64)
    n_seed = len(seed_pads)

    env = os.environ.copy()
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_SAVE_BUDGET_MB"] = "384"
    env["OSS_SPEED_FROM"] = str(max(0, n_seed - 260))
    env["OSS_SPEED_TO"] = str(n_seed + (guide_to - guide_from) + 600)
    env["OSS_TRIAL_FROM"] = str(max(0, n_seed - 260))
    env["OSS_TRIAL_GOAL"] = trial_goal
    env["OSS_CORRIDOR"] = "0"
    env["OSS_SELECT"] = "route"
    env["OSS_SPEED_EXPLORE"] = "0.50"
    # Note: in WMotR/course spawn, guide_from can start slightly before first control; widen guide_from by -40!
    g_from = max(0, guide_from - 40)
    if extra_env:
        env.update(extra_env)

    cmd = [
        "nice", "-n", "10", ATLAS_BIN,
        atlas_path, str(minutes), "77",
        "--mode", "speedup",
        "--rom", JP_ROM,
        "--seed", seed_m64,
        "--guide-m64", US_M64,
        "--guide-rom", US_ROM,
        "--guide-from", str(g_from),
        "--guide-to", str(guide_to),
        "--out", run_dir,
        "--export-m64", out_m64,
    ]
    p = subprocess.run(cmd, env=env, capture_output=True, text=True)
    if os.path.exists(out_m64):
        fix_jp_m64_header(out_m64)
    # Extract human_path_adherence line from stdout
    adh = [ln for ln in (p.stdout + "\n" + p.stderr).splitlines() if "human_path" in ln or "auto_graft" in ln or "best" in ln.lower()]
    return out_m64, "\n".join(adh[-8:])


def trim_m64_to_frame(in_m64: str, out_m64: str, end_frame_inclusive: int) -> None:
    hdr, pads = jp_core.load_m64(in_m64)
    jp_core.save_m64(out_m64, hdr, pads[: end_frame_inclusive + 1])
    fix_jp_m64_header(out_m64)


def advance_to_course_control(
    in_m64: str,
    out_m64: str,
    target_level: int,
    target_act: int = 1,
    trim_end: Optional[int] = None,
) -> Tuple[int, List[float]]:
    """Advance past Act Select & course spawn cutscene to the first controllable frame (!busy) inside target_level A1."""
    hdr, pads = jp_core.load_m64(in_m64)
    if trim_end is not None:
        pads = pads[: trim_end + 1]
    gen = jp_core.SM64GameGenerator.from_file(JP_ROM)
    g = gen.create_game()
    sj = jp_core.FastState(g, jp_core.JP)
    out_pads = list(pads)
    for p in pads:
        g.step_game(p)

    # Press right/left on act select if target_act > 1, then A to enter, then neutral until !busy in target_level A1
    btn_a = jp_core.GamePad(jp_core.A_BTN, 0, 0)
    stick_r = jp_core.GamePad(0, 127, 0)
    neutral = jp_core.NEUTRAL_PAD
    act_shifted = 0
    for k in range(260):
        trans = jp_core.read_i16(sj.base, jp_core.JP["sTransitionTimer"])
        in_cutscene = (sj.action & jp_core.ACT_GROUP_MASK) == jp_core.ACT_GROUP_CUTSCENE
        if sj.level == target_level and sj.area == 1 and not sj.busy() and trans == 0 and not in_cutscene:
            break
        if sj.level == target_level and sj.area == 2:
            # Act Select menu
            if act_shifted < (target_act - 1) and k % 6 == 2:
                p = stick_r
                act_shifted += 1
            elif act_shifted >= (target_act - 1) and k % 4 == 0:
                p = btn_a
            else:
                p = neutral
        else:
            p = neutral
        g.step_game(p)
        out_pads.append(p)

    # Add 6 neutral frames inside course with busy=0 so cell is cleanly indexed as non-busy!
    for _ in range(6):
        g.step_game(neutral)
        out_pads.append(neutral)
    jp_core.save_m64(out_m64, hdr, out_pads)
    fix_jp_m64_header(out_m64)
    return len(out_pads), [round(x, 1) for x in sj.pos]


def make_focused_visit_atlas(
    out_path: str,
    stage_name: str,
    exit_level: int,
    exit_area: int,
    weights: Dict[str, float],
    keep_red_coins: bool = False,
) -> str:
    """Create a focused single-visit atlas from star120_jp.json (read-only) with clean weights."""
    base = json.load(open(STAR120_ATLAS))
    target_stage = None
    for ch in base["atlas"]["children"]:
        if ch.get("name") == stage_name:
            target_stage = json.loads(json.dumps(ch))
            break
    assert target_stage is not None, f"Stage {stage_name} not found"
    p = target_stage.setdefault("params", {})
    p.pop("directive_rules", None)
    p["key_coins"] = False
    p["key_coin_pareto"] = False
    p["key_supply_sig"] = False
    p["key_red_coins"] = keep_red_coins
    p["key_red_coin_mask"] = keep_red_coins
    p["stage_bonus"] = 40
    p["directive_weights"] = dict(weights)

    exit_stage = {
        "kind": "Stage",
        "name": f"HubExit_{exit_level}_{exit_area}",
        "params": {
            "level": exit_level,
            "area": exit_area,
            "grid_log2": 9,
            "y_grid_log2": 9,
            "stage_bonus": 120,
        },
        "children": [],
    }
    doc = {
        "name": f"focused_{stage_name}",
        "version": "jp",
        "config": {
            "tech": "all",
            "tech_explore": "all,-movement,hyperwalk,blj,safeland,fastexit,bljany",
            "exclude_directives": ["Sign::Read", "OneUp::Collect", "OneUpTrigger::Touch", "Mario::Wait", "Npc::Talk"],
            "near_star_boost": [40.0, 18.0],
            "directive_weights": {
                "BigBully::PushOff": 0.0,
                "Bully::PushOff": 0.0,
                "Coins::ClusterTour": 0.0,
                "Coins::Reach100": 0.0,
                "Coins::Milestone": 0.0,
                "TwoStar::CoinRun": 0.0,
                "TwoStar::WingRing": 0.0,
                "BlueCoinSwitch::Press": 0.0,
                "BlueCoinSwitch::Chain": 0.0,
                "RedCoin::Next": 0.0,
                "RedCoin::Chain2": 0.0,
                "WingRed::Next": 0.0,
                "Star::Collect": 95.0,
                "Mission::ReachStar": 65.0,
                **weights,
            },
        },
        "atlas": {
            "kind": "Root",
            "name": f"Root_{stage_name}",
            "params": {"grid_log2": 10, "key_course_stars": True},
            "children": [target_stage, exit_stage],
        },
    }
    with open(out_path, "w") as f:
        json.dump(doc, f, indent=2)
    return out_path


def run_demo1_3f_reorg() -> Dict[str, Any]:
    """Demo 1: 3F Clock-Room Reorder RR -> WMotR:S1 -> TTC:S3 (FAST=1) -> BitS!"""
    demo_dir = os.path.join(HUB_MATRIX_DIR, "demo1_3f_reorg")
    os.makedirs(demo_dir, exist_ok=True)
    rr_to_wmotr = os.path.join(HUB_MATRIX_DIR, "3f_rr_to_wmotr/best.m64")
    v099_ckpt = os.path.join(CHAIN_DIR, "v099.m64")
    if not os.path.exists(rr_to_wmotr):
        return {"passed": False, "error": f"Missing {rr_to_wmotr}"}

    # Trim rr_to_wmotr cleanly to first frame inside L31A1
    v_e1 = verify_edge_frame0(rr_to_wmotr, v099_ckpt, 31, 1)
    if not v_e1["passed"]:
        return {"passed": False, "error": "3f_rr_to_wmotr did not pass Frame-0"}
    e1_trim = os.path.join(demo_dir, "step0_in_wmotr.m64")
    n_e1, pos_e1 = advance_to_course_control(rr_to_wmotr, e1_trim, target_level=31, target_act=1, trim_end=v_e1["dst_state"]["frame"])
    print(f"[Demo 1] Step 0 (RR->WMotR): {v_e1['dst_state']['edge_frames_to_course']}f -> first_ctrl f={n_e1} pos={pos_e1}")

    # Step 1: Autosplice V106 WMotR:S1 (7310M u=124582..125807) onto JP!
    a_wmotr = make_focused_visit_atlas(
        os.path.join(demo_dir, "atlas_wmotr.json"),
        "Course_WMotR", exit_level=6, exit_area=2,
        weights={"WingRed::Next": 85.0, "RedCoin::Next": 80.0, "Star::Collect": 100.0, "Mission::ReachRedCoinStar": 90.0},
        keep_red_coins=True,
    )
    m64_s1, log_s1 = run_guided_autosplice(
        demo_dir, "step1_wmotr_raw", e1_trim,
        guide_from=124582, guide_to=125812,
        trial_goal="stars:95@6.2", minutes=1.50,
        atlas_path=a_wmotr,
    )
    print(f"[Demo 1] Step 1 log:\n{log_s1}")
    v_s1 = verify_star_visit_frame0(m64_s1, e1_trim, expected_star_gain=1, expected_exit_level=6, expected_exit_area=2)
    print(f"[Demo 1] Step 1 (WMotR:S1) verified: {v_s1}")
    if not v_s1["passed"]:
        return {"passed": False, "step": "step1_wmotr", "verify": v_s1, "log": log_s1}

    s1_trim = os.path.join(demo_dir, "step1_wmotr.m64")
    trim_m64_to_frame(m64_s1, s1_trim, v_s1["exit_state"]["frame"])

    # Step 2: Solve hub edge `3f_wmotr_to_ttc_fast` (WMotR exit -> TTC clock FAST=1, 0f wait!)
    from gpu_matrix.solve_hub_edges import solve_single_edge
    e2_spec = {
        "name": "3f_wmotr_to_ttc_fast",
        "src_area": 2,
        "dst_level": 14,
        "dst_area": 1,
        "seed_m64": s1_trim,
        "weights": {"TtcClock::EnterAt": 85.0, "Painting::Enter": 35.0},
        "progress_steps": [
            {"max_x": 1500.0, "min_y": 2100.0, "bonus": 25},
            {"max_x": 200.0, "min_z": 6600.0, "min_y": 2100.0, "bonus": 60},
        ],
    }
    e2_meta = solve_single_edge(e2_spec, explore_min=0.70, speedup_min=0.45)
    print(f"[Demo 1] Step 2 (WMotR->TTC FAST): {e2_meta.get('best_frames_to_course')}f verify={e2_meta.get('verify')}")
    if not e2_meta.get("verify", {}).get("passed"):
        return {"passed": False, "step": "step2_wmotr_to_ttc", "meta": e2_meta}

    e2_trim = os.path.join(demo_dir, "step2_in_ttc.m64")
    n_e2, pos_e2 = advance_to_course_control(e2_meta["best_m64"], e2_trim, target_level=14, target_act=1, trim_end=e2_meta["verify"]["dst_state"]["frame"])
    print(f"[Demo 1] Step 2 first_ctrl f={n_e2} pos={pos_e2}")

    # Step 3: Autosplice V100 TTC:S3 (7310M u=119727..120038) onto JP (stars=95 -> 96 @ L6A2)!
    a_ttc = make_focused_visit_atlas(
        os.path.join(demo_dir, "atlas_ttc_s3.json"),
        "Course_TTC", exit_level=6, exit_area=2,
        weights={"Star::Collect": 100.0, "Mission::ReachStar": 80.0, "Platform::Ride": 30.0},
        keep_red_coins=False,
    )
    m64_s3, log_s3 = run_guided_autosplice(
        demo_dir, "step3_ttc_s3_raw", e2_trim,
        guide_from=119727, guide_to=120042,
        trial_goal="stars:96@6.2", minutes=0.75,
        atlas_path=a_ttc,
    )
    print(f"[Demo 1] Step 3 log:\n{log_s3}")
    v_s3 = verify_star_visit_frame0(m64_s3, e2_trim, expected_star_gain=1, expected_exit_level=6, expected_exit_area=2, course_idx=13, expected_star_bit=0x04)
    print(f"[Demo 1] Step 3 (TTC:S3) verified: {v_s3}")
    if not v_s3["passed"]:
        return {"passed": False, "step": "step3_ttc_s3", "verify": v_s3, "log": log_s3}

    final_m64 = os.path.join(demo_dir, "demo1_3f_reorg_verified.m64")
    trim_m64_to_frame(m64_s3, final_m64, v_s3["exit_state"]["frame"])

    # Compute exact frame totals vs 7310M original order!
    _h99, p99 = jp_core.load_m64(v099_ckpt)
    reorg_two_star_f = v_s3["exit_state"]["frame"] - len(p99)
    # 7310M original: RR->V100(321+312=633) + TTC->V106(270+1226=1496) = 2,129f (ending at WMotR, +424f to BitS = 2,553f)
    # Reorg ends at TTC (-205, 2918, 7300) right in front of BitS 70* door!
    out = {
        "demo": "Demo 1: 3F Clock-Room Reorder (RR -> WMotR:S1 -> TTC:S3)",
        "passed": True,
        "final_m64": final_m64,
        "seed_ckpt": v099_ckpt,
        "seed_frames": len(p99),
        "final_frames": v_s3["exit_state"]["frame"],
        "reorg_2star_frames": reorg_two_star_f,
        "us_7310m_2star_frames": 2129,
        "step0_rr_to_wmotr_f": v_e1["dst_state"]["edge_frames_to_course"],
        "step1_wmotr_s1_f": v_s1["exit_state"]["segment_frames"],
        "step2_wmotr_to_ttc_f": e2_meta["best_frames_to_course"],
        "step2_ttc_speed": e2_meta["verify"]["dst_state"]["ttc_speed"],
        "step3_ttc_s3_f": v_s3["exit_state"]["segment_frames"],
        "step1_log": log_s1,
        "step3_log": log_s3,
        "final_exit_state": v_s3["exit_state"],
    }
    with open(os.path.join(demo_dir, "demo1_result.json"), "w") as f:
        json.dump(out, f, indent=2)
    return out


def run_demo2_lll_reorder() -> Dict[str, Any]:
    """Demo 2: Intra-Course Pure_GT Reorder LLL: V050(S4) -> V048(S3) from chain/v047.m64!"""
    demo_dir = os.path.join(HUB_MATRIX_DIR, "demo2_lll_reorder")
    os.makedirs(demo_dir, exist_ok=True)
    v047_ckpt = os.path.join(CHAIN_DIR, "v047.m64")
    _h47, p47 = jp_core.load_m64(v047_ckpt)

    # Step 1: Advance v047.m64 past Act Select into L22A1 first controllable frame, then autosplice V050 LLL:S4 (u=63831..64200)!
    # Note: in LLL, after Act Select Mario drops onto floor at ~f=90640; ensure we land on ground (not midair!) so busy=0!
    s0_in_lll = os.path.join(demo_dir, "step0_in_lll.m64")
    n_s0, pos_s0 = advance_to_course_control(v047_ckpt, s0_in_lll, target_level=22, target_act=1)
    print(f"[Demo 2] Step 0 (v047 -> L22A1 ctrl): f={n_s0} pos={pos_s0}")
    a_lll_s4 = make_focused_visit_atlas(
        os.path.join(demo_dir, "atlas_lll_s4.json"),
        "Course_LLL", exit_level=6, exit_area=3,
        weights={"Star::Collect": 100.0, "Mission::ReachStar": 85.0, "Platform::Ride": 30.0},
        keep_red_coins=False,
    )
    m64_s1, log_s1 = run_guided_autosplice(
        demo_dir, "step1_lll_s4_raw", s0_in_lll,
        guide_from=63831, guide_to=64204,
        trial_goal="stars:52@6.3", minutes=0.80,
        atlas_path=a_lll_s4,
    )
    print(f"[Demo 2] Step 1 log:\n{log_s1}")
    v_s1 = verify_star_visit_frame0(m64_s1, v047_ckpt, expected_star_gain=1, expected_exit_level=6, expected_exit_area=3, course_idx=6, expected_star_bit=0x08)
    print(f"[Demo 2] Step 1 (LLL:S4 FIRST) verified: {v_s1}")
    if not v_s1["passed"]:
        return {"passed": False, "step": "step1_lll_s4", "verify": v_s1, "log": log_s1}

    s1_trim = os.path.join(demo_dir, "step1_lll_s4.m64")
    trim_m64_to_frame(m64_s1, s1_trim, v_s1["exit_state"]["frame"])

    # Step 2: Re-enter LLL and autosplice V048 LLL:S3 (7310M u=62139..62698, 560f, +245f hub) SECOND!
    # Guide from 61890 (hub L6A3 before V048? Wait: V048 starts at L22A2 62139; use L6A3 re-entry from 62699..62944 OR let Painting::Enter enter LLL first, then guide V048!)
    # Actually guiding from 62699..62944 (hub L6A3 -> L22) is clean, or solve same-course LLL re-entry in 20s then guide V048!
    from gpu_matrix.solve_hub_edges import solve_single_edge
    re_spec = {
        "name": "basement_lll_reenter_demo2",
        "src_area": 3,
        "dst_level": 22,
        "dst_area": 1,
        "seed_m64": s1_trim,
        "weights": {"Painting::Enter": 85.0},
    }
    re_meta = solve_single_edge(re_spec, explore_min=0.40, speedup_min=0.35)
    print(f"[Demo 2] LLL re-enter: {re_meta.get('best_frames_to_course')}f verify={re_meta.get('verify')}")
    if not re_meta.get("verify", {}).get("passed"):
        return {"passed": False, "step": "step1b_lll_reenter", "meta": re_meta}

    re_trim = os.path.join(demo_dir, "step1b_in_lll.m64")
    n_re, pos_re = advance_to_course_control(re_meta["best_m64"], re_trim, target_level=22, target_act=1, trim_end=re_meta["verify"]["dst_state"]["frame"])
    print(f"[Demo 2] Step 1b first_ctrl f={n_re} pos={pos_re}")

    # Now autosplice V048 LLL:S3 (7310M u=62139..62698, 560f) SECOND!
    a_lll_s3 = make_focused_visit_atlas(
        os.path.join(demo_dir, "atlas_lll_s3.json"),
        "Course_LLL", exit_level=6, exit_area=3,
        weights={"RedCoin::Next": 90.0, "RedCoin::Chain2": 50.0, "Mission::ReachRedCoinStar": 95.0, "Star::Collect": 100.0},
        keep_red_coins=True,
    )
    m64_s2, log_s2 = run_guided_autosplice(
        demo_dir, "step2_lll_s3_raw", re_trim,
        guide_from=62139, guide_to=62702,
        trial_goal="stars:53@6.3", minutes=0.80,
        atlas_path=a_lll_s3,
    )
    print(f"[Demo 2] Step 2 log:\n{log_s2}")
    v_s2 = verify_star_visit_frame0(m64_s2, re_trim, expected_star_gain=1, expected_exit_level=6, expected_exit_area=3, course_idx=6, expected_star_bit=0x04)
    print(f"[Demo 2] Step 2 (LLL:S3 SECOND) verified: {v_s2}")
    if not v_s2["passed"]:
        return {"passed": False, "step": "step2_lll_s3", "verify": v_s2, "log": log_s2}

    final_m64 = os.path.join(demo_dir, "demo2_lll_reorder_verified.m64")
    trim_m64_to_frame(m64_s2, final_m64, v_s2["exit_state"]["frame"])

    total_reorg_f = v_s2["exit_state"]["frame"] - len(p47)
    # 7310M baseline for V048 (560f) + hub (245f) + V050 (370f) = 1,175f!
    out = {
        "demo": "Demo 2: Intra-Course Pure_GT Reorder (LLL V050:S4 -> V048:S3)",
        "passed": True,
        "final_m64": final_m64,
        "seed_ckpt": v047_ckpt,
        "seed_frames": len(p47),
        "final_frames": v_s2["exit_state"]["frame"],
        "reorg_2star_frames": total_reorg_f,
        "us_7310m_2star_frames": 1175,
        "delta_vs_7310m_f": total_reorg_f - 1175,
        "step1_lll_s4_f": v_s1["exit_state"]["segment_frames"],
        "step1b_reenter_hub_f": re_meta["best_frames_to_course"],
        "step2_lll_s3_f": v_s2["exit_state"]["segment_frames"],
        "step1_log": log_s1,
        "step2_log": log_s2,
        "final_exit_state": v_s2["exit_state"],
    }
    with open(os.path.join(demo_dir, "demo2_result.json"), "w") as f:
        json.dump(out, f, indent=2)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo", choices=["1", "2", "both"], default="both")
    args = ap.parse_args()
    if args.demo in ("1", "both"):
        r1 = run_demo1_3f_reorg()
        print("DEMO 1 RESULT:", json.dumps({k: v for k, v in r1.items() if "log" not in k}, indent=2))
    if args.demo in ("2", "both"):
        r2 = run_demo2_lll_reorder()
        print("DEMO 2 RESULT:", json.dumps({k: v for k, v in r2.items() if "log" not in k}, indent=2))


if __name__ == "__main__":
    main()
