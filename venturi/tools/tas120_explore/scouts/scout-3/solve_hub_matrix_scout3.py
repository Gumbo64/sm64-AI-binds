#!/usr/bin/env python3
"""Solve & --mode speedup-polish the remaining 14 same-floor hub-matrix edges for scout-3.

Strict 1T (`RAYON_NUM_THREADS=1`, `nice -n 10`), exact JP 0x400 headers, exact seed prefix match,
continuous Frame-0 JP WASM verification, writes `runs/hub_matrix/scout-3/edges.json`.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import struct
import subprocess
import sys
import time
from typing import Any, Dict, List, Optional

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core

BASE_DIR = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
ATLAS_BIN = os.path.join(BASE_DIR, "target/release/atlas_search")
JP_ROM = "/workspaces/sm64-combined/baserom.jp.z64"
CHAIN_DIR = os.path.join(BASE_DIR, "tools/jp_port/chain")
OUT_ROOT = os.path.join(BASE_DIR, "runs/hub_matrix/scout-3")
EDGES_JSON = os.path.join(OUT_ROOT, "edges.json")

MAIN_COURSE_LEVELS = {4, 5, 7, 8, 9, 10, 11, 12, 13, 14, 15, 22, 23, 24, 36}


def fix_jp_m64_header(m64_path: str) -> None:
    """Ensure proper JP 0x400 M64 header (crc=0x4EAA3D0E, country=0x004A)."""
    with open(m64_path, "rb") as f:
        data = bytearray(f.read())
    if len(data) < 0x400 or data[:4] != b"M64\x1a":
        return
    struct.pack_into("<I", data, 0xE4, 0x4EAA3D0E)
    struct.pack_into("<H", data, 0xE8, 0x004A)
    with open(m64_path, "wb") as f:
        f.write(data)


def trim_m64(src_path: str, dst_path: str, n_frames: int, exact_seed_path: Optional[str] = None) -> None:
    """Trim an M64 file to exact n_frames, optionally enforcing exact seed prefix bytes, and enforce JP 0x400 header."""
    with open(src_path, "rb") as f:
        data = bytearray(f.read())
    hdr = bytearray(data[:0x400])
    body = bytearray(data[0x400 : 0x400 + n_frames * 4])
    if exact_seed_path is not None:
        with open(exact_seed_path, "rb") as sf:
            sdata = sf.read()
        sbody = sdata[0x400:]
        n_copy = min(len(sbody), len(body))
        body[:n_copy] = sbody[:n_copy]
    actual = len(body) // 4
    struct.pack_into("<I", hdr, 0x18, actual)  # length_samples
    struct.pack_into("<I", hdr, 0xE4, 0x4EAA3D0E)
    struct.pack_into("<H", hdr, 0xE8, 0x004A)
    with open(dst_path, "wb") as f:
        f.write(hdr)
        f.write(body)


def make_hub_edge_atlas(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Build a focused atlas for single-hop or multi-hop hub transitions.

    Every Stage enforces `min_stars: seed_stars` so ZERO pre-seed cells from earlier visits
    ever pollute the hub or target archives!
    """
    name = spec["name"]
    dst_lv = spec["dst_level"]
    dst_ar = spec.get("dst_area", 1)
    min_stars = spec["seed_stars"]

    if "custom_stages" in spec:
        import copy
        stages = copy.deepcopy(spec["custom_stages"])
        for st in stages:
            st.setdefault("params", {})["min_stars"] = min_stars
        global_weights = spec.get("global_weights", {})
    else:
        hub_params: Dict[str, Any] = {
            "level": 6,
            "area": spec["src_area"],
            "min_stars": min_stars,
            "grid_log2": 7,
            "y_grid_log2": 7,
            "stage_bonus": 40,
            "directive_weights": spec["weights"],
        }
        if spec.get("progress_steps"):
            hub_params["progress"] = {"kind": "thresholds", "steps": spec["progress_steps"]}
        hub_stage = {
            "kind": "Stage",
            "name": f"Hub_{name}",
            "params": hub_params,
            "children": spec.get("extra_children", []),
        }
        dst_stage = {
            "kind": "Stage",
            "name": f"Target_{name}",
            "params": {
                "level": dst_lv,
                "area": dst_ar,
                "min_stars": min_stars,
                "grid_log2": 9,
                "y_grid_log2": 9,
                "stage_bonus": 300,
            },
            "children": [],
        }
        stages = [hub_stage, dst_stage]
        # Act-select bonus for main courses (skip THI 13 since area=2 is also Tiny Island!).
        if dst_lv in MAIN_COURSE_LEVELS and dst_lv != 13:
            stages.append({
                "kind": "Stage",
                "name": f"TargetActSelect_{name}",
                "params": {
                    "level": dst_lv,
                    "area": 2,
                    "min_stars": min_stars,
                    "grid_log2": 10,
                    "y_grid_log2": 10,
                    "stage_bonus": 180,
                },
                "children": [],
            })
        global_weights = spec["weights"]

    base_weights = {
        "Star::Collect": 0.0,
        "Npc::Talk": 0.0,
        "Mips::Catch": 0.0,
        "Painting::Enter": 0.0,
        "TtcClock::EnterAt": 0.0,
        "SecretEntrance::Enter": 0.0,
        "BowserStage::Enter": 0.0,
        "StarDoor::Enter": 0.0,
        "KeyDoor::Enter": 0.0,
        "Door::Enter": 0.0,
        "WarpHole::Enter": 0.0,
        "BbhEntrance::Enter": 0.0,
        "Boo::HitFromBehind": 0.0,
        "Mario::GoToCastle": 0.0,
        **global_weights,
    }
    return {
        "name": f"hub_edge_{name}",
        "version": "jp",
        "config": {
            "tech": "all",
            "tech_explore": "all,-movement,hyperwalk,blj,safeland,fastexit,bljany",
            "exclude_directives": spec.get(
                "exclude_directives",
                ["Sign::Read", "OneUp::Collect", "OneUpTrigger::Touch", "Mario::Wait"],
            ),
            "directive_weights": base_weights,
        },
        "atlas": {
            "kind": "Root",
            "name": f"Root_{name}",
            "params": {"grid_log2": 10},
            "children": stages,
        },
    }


def verify_edge_frame0(
    m64_path: str,
    seed_m64: str,
    target_level: int,
    target_area: int = 1,
    require_via_level: Optional[int] = None,
) -> Dict[str, Any]:
    """Continuous Frame-0 JP WASM verification + exact edge timing & exit telemetry."""
    _hs, seed_pads = jp_core.load_m64(seed_m64)
    _h, pads = jp_core.load_m64(m64_path)
    n_seed = len(seed_pads)
    prefix_match = sum(
        1 for i in range(min(n_seed, len(pads)))
        if (pads[i].button, pads[i].stick_x, pads[i].stick_y)
        == (seed_pads[i].button, seed_pads[i].stick_x, seed_pads[i].stick_y)
    )
    gen = jp_core.SM64GameGenerator.from_file(JP_ROM)
    g = gen.create_game()
    sj = jp_core.FastState(g, jp_core.JP)

    start_pos = None
    start_stars = None
    saw_via = require_via_level is None
    first_act_sel_f = None
    first_dst_f = None
    dst_state = None
    for i, p in enumerate(pads):
        g.step_game(p)
        if i == n_seed - 1:
            start_pos = [round(x, 1) for x in sj.pos]
            start_stars = sj.stars
        if i >= n_seed:
            if require_via_level is not None and sj.level == require_via_level:
                saw_via = True
            if (
                first_act_sel_f is None
                and sj.level == target_level
                and sj.area == 2
                and target_level in MAIN_COURSE_LEVELS
            ):
                first_act_sel_f = i
            if first_dst_f is None and saw_via and sj.level == target_level and sj.area == target_area:
                first_dst_f = i
                ttc_spd = jp_core.read_i16(sj.base, jp_core.JP["gTTCSpeedSetting"])
                dst_state = {
                    "frame": i,
                    "edge_frames_to_course": i - n_seed,
                    "edge_frames_to_act_select": (first_act_sel_f - n_seed) if first_act_sel_f is not None else None,
                    "level": sj.level,
                    "area": sj.area,
                    "act": sj.act,
                    "stars": sj.stars,
                    "pos": [round(x, 1) for x in sj.pos],
                    "rng": f"0x{sj.rng:04x}",
                    "gt": sj.gt,
                    "ttc_speed": ttc_spd,
                }
                break

    raw = open(m64_path, "rb").read(0x100)
    crc = struct.unpack_from("<I", raw, 0xE4)[0]
    cc = struct.unpack_from("<H", raw, 0xE8)[0]

    return {
        "passed": first_dst_f is not None and prefix_match == n_seed and crc == 0x4EAA3D0E and cc == 0x004A,
        "reached": first_dst_f is not None,
        "seed_frames": n_seed,
        "total_frames": len(pads),
        "prefix_match": f"{prefix_match}/{n_seed}",
        "pref_ok": prefix_match == n_seed,
        "start_pos": start_pos,
        "start_stars": start_stars,
        "crc": f"0x{crc:08x}",
        "country": f"0x{cc:04x}",
        "dst_state": dst_state,
    }


def solve_single_edge(spec: Dict[str, Any], explore_min: float, speedup_min: float) -> Dict[str, Any]:
    name = spec["name"]
    out_dir = os.path.join(OUT_ROOT, name)
    os.makedirs(out_dir, exist_ok=True)
    atlas_path = os.path.join(out_dir, "atlas.json")
    explore_dir = os.path.join(out_dir, "explore_run")
    explore_m64 = os.path.join(out_dir, "explore.m64")
    speed_dir = os.path.join(out_dir, "speedup_run")
    best_m64 = os.path.join(out_dir, "best.m64")
    flat_m64 = os.path.join(OUT_ROOT, f"{name}.m64")

    atlas = make_hub_edge_atlas(spec)
    with open(atlas_path, "w") as f:
        json.dump(atlas, f, indent=2)

    _hs, seed_pads = jp_core.load_m64(spec["seed_m64"])
    n_seed = len(seed_pads)
    dst_lv = spec["dst_level"]
    dst_ar = spec.get("dst_area", 1)
    req_via = spec.get("require_via_level")

    env = os.environ.copy()
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_SAVE_BUDGET_MB"] = "256"
    env["OSS_TRIAL_GOAL"] = f"zone:{dst_lv}.{dst_ar}"
    env["OSS_TRIAL_FROM"] = str(n_seed)
    env["OBRRT_PAINTING_FAST"] = "1"
    env["OBRRT_FAST_MODAL"] = "1"
    if spec.get("extra_env"):
        env.update(spec["extra_env"])

    exp_t = spec.get("explore_min", explore_min)
    sp_t = spec.get("speedup_min", speedup_min)

    t0 = time.time()
    cmd_exp = [
        "nice", "-n", "10", ATLAS_BIN,
        atlas_path, str(exp_t), "42",
        "--mode", "explore",
        "--rom", JP_ROM,
        "--seed", spec["seed_m64"],
        "--out", explore_dir,
        "--export-m64", explore_m64,
    ]
    p1 = subprocess.run(cmd_exp, env=env, capture_output=True, text=True)
    exp_sec = round(time.time() - t0, 1)

    if not os.path.exists(explore_m64):
        return {
            "edge_name": name,
            "batch": spec["batch"],
            "verified": False,
            "error": "no explore.m64",
            "explore_sec": exp_sec,
            "stderr_tail": p1.stderr[-500:],
            "stdout_tail": p1.stdout[-500:],
        }
    fix_jp_m64_header(explore_m64)
    v_exp = verify_edge_frame0(explore_m64, spec["seed_m64"], dst_lv, dst_ar, req_via)
    if not v_exp["reached"]:
        return {
            "edge_name": name,
            "batch": spec["batch"],
            "verified": False,
            "error": "explore did not reach target",
            "explore_sec": exp_sec,
            "verify_exp": v_exp,
            "stdout_tail": p1.stdout[-500:],
        }

    # Phase 2: --mode speedup polish strictly from n_seed (100% prefix-preserving!)
    hit_f = v_exp["dst_state"]["frame"]
    env_sp = env.copy()
    env_sp["OSS_SPEED_FROM"] = str(n_seed)
    env_sp["OSS_SPEED_TO"] = str(hit_f + 5)
    env_sp["OSS_CORRIDOR"] = "0"
    env_sp["OSS_SPEED_EXPLORE"] = "0.35"

    t1 = time.time()
    cmd_sp = [
        "nice", "-n", "10", ATLAS_BIN,
        atlas_path, str(sp_t), "101",
        "--mode", "speedup",
        "--rom", JP_ROM,
        "--load-m64", explore_m64,
        "--out", speed_dir,
        "--export-m64", best_m64,
    ]
    p2 = subprocess.run(cmd_sp, env=env_sp, capture_output=True, text=True)
    sp_sec = round(time.time() - t1, 1)

    chosen_src = explore_m64
    v_best = v_exp
    if os.path.exists(best_m64):
        fix_jp_m64_header(best_m64)
        v_sp = verify_edge_frame0(best_m64, spec["seed_m64"], dst_lv, dst_ar, req_via)
        if v_sp["reached"] and v_sp["dst_state"]["frame"] <= v_exp["dst_state"]["frame"]:
            chosen_src = best_m64
            v_best = v_sp

    # Trim cleanly to hit_f + 2 frames. If explore branched 1 frame early (n_seed - 1),
    # test restoring exact seed prefix bytes (0..n_seed-1) first so we get 100% n_seed/n_seed match!
    final_frames = v_best["dst_state"]["frame"] + 2
    tmp_trim = os.path.join(out_dir, "_trimmed.m64")
    if not v_best["pref_ok"]:
        trim_m64(chosen_src, tmp_trim, final_frames, exact_seed_path=spec["seed_m64"])
        v_exact = verify_edge_frame0(tmp_trim, spec["seed_m64"], dst_lv, dst_ar, req_via)
        if v_exact["passed"]:
            final_frames = v_exact["dst_state"]["frame"] + 2
            trim_m64(tmp_trim, best_m64, final_frames)
            os.remove(tmp_trim)
        else:
            trim_m64(chosen_src, tmp_trim, final_frames)
            shutil.move(tmp_trim, best_m64)
    else:
        trim_m64(chosen_src, tmp_trim, final_frames)
        shutil.move(tmp_trim, best_m64)
    shutil.copy2(best_m64, flat_m64)

    # Final continuous Frame-0 re-verification on the trimmed flat_m64
    v_final = verify_edge_frame0(flat_m64, spec["seed_m64"], dst_lv, dst_ar, req_via)

    ds = v_final["dst_state"]
    meta = {
        "edge_name": name,
        "batch": spec["batch"],
        "from_checkpoint_m64": os.path.relpath(spec["seed_m64"], BASE_DIR),
        "best_m64": os.path.relpath(flat_m64, BASE_DIR),
        "best_m64_subdir": os.path.relpath(best_m64, BASE_DIR),
        "target_zone": f"{dst_lv}.{dst_ar}",
        "verified": v_final["passed"],
        "pref_ok": v_final["pref_ok"],
        "prefix_match": v_final["prefix_match"],
        "crc": v_final["crc"],
        "country": v_final["country"],
        "start_f": n_seed,
        "end_f": ds["frame"] if ds else None,
        "dur_f": ds["edge_frames_to_course"] if ds else None,
        "explore_frames_to_course": v_exp["dst_state"]["edge_frames_to_course"],
        "best_frames_to_course": ds["edge_frames_to_course"] if ds else None,
        "best_frames_to_act_select": ds["edge_frames_to_act_select"] if ds else None,
        "speedup_saved_f": (
            v_exp["dst_state"]["edge_frames_to_course"] - ds["edge_frames_to_course"]
            if ds else 0
        ),
        "start_stars": v_final["start_stars"],
        "start_pos": v_final["start_pos"],
        "end_pos": ds["pos"] if ds else None,
        "end_act": f"0x{ds['act']:x}" if ds else None,
        "rng": ds["rng"] if ds else None,
        "gt": ds["gt"] if ds else None,
        "ttc_speed": ds["ttc_speed"] if ds else None,
        "explore_sec": exp_sec,
        "speedup_sec": sp_sec,
    }
    with open(os.path.join(out_dir, "meta.json"), "w") as f:
        json.dump(meta, f, indent=2)
    return meta


ALL_SPECS: List[Dict[str, Any]] = [
    # ==================== BATCH 1: 5 remaining 2F edges ====================
    {
        "name": "2f_thi_to_wdw",
        "batch": "2f",
        "src_area": 2,
        "dst_level": 11,
        "dst_area": 1,
        "seed_stars": 80,
        "seed_m64": os.path.join(CHAIN_DIR, "v080.m64"),
        "weights": {"Painting::Enter": 85.0, "Door::Enter": 35.0},
        "progress_steps": [
            {"min_x": -3000.0, "max_y": 2300.0, "bonus": 25},
            {"min_x": -1600.0, "max_z": 1200.0, "bonus": 55},
            {"min_x": -1100.0, "max_z": 400.0, "bonus": 80},
        ],
    },
    {
        "name": "2f_wdw_to_thi",
        "batch": "2f",
        "src_area": 2,
        "dst_level": 13,
        "dst_area": 1,
        "seed_stars": 89,
        "seed_m64": os.path.join(CHAIN_DIR, "v092.m64"),
        "weights": {"Painting::Enter": 85.0, "Door::Enter": 45.0},
        # THI Huge painting (13.1) is at (-5614, 1510, -3292)!
        "progress_steps": [
            {"max_x": -1800.0, "max_z": 1200.0, "bonus": 20},
            {"max_x": -3200.0, "max_z": 200.0, "bonus": 45},
            {"max_x": -4200.0, "max_z": -1500.0, "bonus": 80},
        ],
    },
    {
        "name": "2f_sl_to_ttm",
        "batch": "2f",
        "src_area": 2,
        "dst_level": 36,
        "dst_area": 1,
        "seed_stars": 85,
        "seed_m64": os.path.join(CHAIN_DIR, "v086.m64"),
        "weights": {"Painting::Enter": 85.0, "Door::Enter": 35.0},
        "progress_steps": [
            {"max_x": 1500.0, "bonus": 25},
            {"max_x": 200.0, "min_z": 1500.0, "bonus": 55},
            {"max_x": -200.0, "min_z": 2800.0, "bonus": 80},
        ],
    },
    {
        "name": "2f_sl_to_thi",
        "batch": "2f",
        "src_area": 2,
        "dst_level": 13,
        "dst_area": 1,
        "seed_stars": 85,
        "seed_m64": os.path.join(CHAIN_DIR, "v086.m64"),
        "weights": {"Painting::Enter": 85.0, "Door::Enter": 45.0},
        # THI Huge painting (13.1) is at (-5614, 1510, -3292)!
        "progress_steps": [
            {"max_x": 1000.0, "bonus": 20},
            {"max_x": -1800.0, "max_z": 1000.0, "bonus": 45},
            {"max_x": -3800.0, "max_z": -1200.0, "bonus": 80},
        ],
    },
    {
        "name": "2f_sl_to_3f_stairs",
        "batch": "2f",
        "src_area": 2,
        "dst_level": 15,
        "dst_area": 1,
        "seed_stars": 85,
        "seed_m64": os.path.join(CHAIN_DIR, "v086.m64"),
        "weights": {"Painting::Enter": 85.0, "StarDoor::Enter": 70.0, "Door::Enter": 35.0},
        "progress_steps": [
            {"max_x": 1500.0, "bonus": 15},
            {"max_x": 500.0, "min_z": 2800.0, "bonus": 35},
            {"min_y": 2150.0, "min_z": 4800.0, "bonus": 65},
            {"max_x": -1800.0, "min_y": 2500.0, "bonus": 95},
        ],
        "extra_children": [
            {
                "kind": "Side",
                "name": "UpstairsStarDoor50",
                "params": {"point": [-250, 2253, 4900], "normal": [0, 0, -1], "radius": 2000},
            }
        ],
        "explore_min": 0.75,
        "speedup_min": 0.45,
    },
    # ==================== BATCH 2: 4 remaining 3F/Basement edges ====================
    {
        "name": "3f_rr_to_bits",
        "batch": "3f_bsmt",
        "src_area": 2,
        "dst_level": 21,
        "dst_area": 1,
        "seed_stars": 94,
        "seed_m64": os.path.join(CHAIN_DIR, "v099.m64"),
        "weights": {
            "BowserStage::Enter": 80.0,
            "StarDoor::Enter": 60.0,
            "Tech::EndlessStairsBlj": 45.0,
            "Door::Enter": 25.0,
        },
        "progress_steps": [
            {"min_x": -1600.0, "min_y": 2100.0, "bonus": 15},
            {"max_z": 6000.0, "min_y": 2100.0, "bonus": 35},
            {"min_y": 3050.0, "max_z": 1000.0, "bonus": 65},
            {"min_y": 4600.0, "max_z": -2200.0, "bonus": 100},
        ],
        "extra_children": [
            {
                "kind": "Lens",
                "name": "EndlessStairsBLJ",
                "params": {
                    "center": [-210, 3174, 3050],
                    "radius": 500,
                    "grid_log2": 7,
                    "speed_step": 40,
                    "yaw_sectors": 4,
                    "payoff_speed": 90,
                },
            }
        ],
        "explore_min": 0.85,
        "speedup_min": 0.50,
    },
    {
        "name": "basement_ssl_to_hmc",
        "batch": "3f_bsmt",
        "src_area": 3,
        "dst_level": 7,
        "dst_area": 1,
        "seed_stars": 64,
        "seed_m64": os.path.join(CHAIN_DIR, "v059.m64"),
        "weights": {"Painting::Enter": 85.0, "Door::Enter": 35.0},
        "progress_steps": [
            {"min_x": -1200.0, "bonus": 20},
            {"min_x": 800.0, "bonus": 45},
            {"min_x": 1800.0, "max_y": -1100.0, "bonus": 80},
        ],
    },
    {
        "name": "basement_hmc_de_pause_lobby",
        "batch": "3f_bsmt",
        "src_area": 3,
        "dst_level": 6,
        "dst_area": 1,
        "seed_stars": 50,
        "seed_m64": os.path.join(CHAIN_DIR, "v046.m64"),
        "require_via_level": 7,
        "global_weights": {"Painting::Enter": 85.0, "Mario::GoToCastle": 120.0},
        "custom_stages": [
            {
                "kind": "Stage",
                "name": "Hub_HmcPool",
                "params": {
                    "level": 6,
                    "area": 3,
                    "grid_log2": 7,
                    "y_grid_log2": 7,
                    "stage_bonus": 40,
                    "directive_weights": {"Painting::Enter": 95.0, "Door::Enter": 0.0},
                    "progress": {
                        "kind": "thresholds",
                        "steps": [{"min_x": 2000.0, "min_z": -2300.0, "bonus": 30}],
                    },
                },
                "children": [],
            },
            {
                "kind": "Stage",
                "name": "Hmc_ActSelect",
                "params": {
                    "level": 7,
                    "area": 2,
                    "grid_log2": 10,
                    "y_grid_log2": 10,
                    "stage_bonus": 110,
                },
                "children": [],
            },
            {
                "kind": "Stage",
                "name": "Hmc_PauseExit",
                "params": {
                    "level": 7,
                    "area": 1,
                    "grid_log2": 9,
                    "y_grid_log2": 9,
                    "stage_bonus": 180,
                    "directive_weights": {"Mario::GoToCastle": 140.0},
                },
                "children": [],
            },
            {
                "kind": "Stage",
                "name": "Target_Lobby",
                "params": {
                    "level": 6,
                    "area": 1,
                    "grid_log2": 9,
                    "y_grid_log2": 9,
                    "stage_bonus": 300,
                },
                "children": [],
            },
        ],
    },
    {
        "name": "basement_hmc_de_to_lll",
        "batch": "3f_bsmt",
        "src_area": 3,
        "dst_level": 22,
        "dst_area": 1,
        "seed_stars": 50,
        "seed_m64": os.path.join(CHAIN_DIR, "v046.m64"),
        "weights": {"Painting::Enter": 85.0, "Door::Enter": 35.0},
        "progress_steps": [
            {"max_x": 1000.0, "bonus": 25},
            {"max_x": -500.0, "max_z": -2600.0, "bonus": 55},
            {"max_x": -1000.0, "max_z": -3400.0, "bonus": 80},
        ],
    },
    # ==================== BATCH 3: 5 1F Lobby edges ====================
    {
        "name": "1f_ccm_to_wf",
        "batch": "1f",
        "src_area": 1,
        "dst_level": 24,
        "dst_area": 1,
        "seed_stars": 8,
        "seed_m64": os.path.join(CHAIN_DIR, "v006.m64"),
        "weights": {"Painting::Enter": 85.0, "StarDoor::Enter": 50.0, "Door::Enter": 45.0},
        "progress_steps": [
            {"min_z": -2500.0, "bonus": 20},
            {"min_x": -800.0, "bonus": 45},
            {"min_x": -100.0, "max_z": -2000.0, "bonus": 80},
        ],
    },
    {
        "name": "1f_ccm_to_bob",
        "batch": "1f",
        "src_area": 1,
        "dst_level": 9,
        "dst_area": 1,
        "seed_stars": 8,
        "seed_m64": os.path.join(CHAIN_DIR, "v006.m64"),
        "weights": {"Painting::Enter": 85.0, "Door::Enter": 45.0},
        "progress_steps": [
            {"min_z": -2500.0, "bonus": 20},
            {"max_x": -3000.0, "min_z": -1200.0, "bonus": 50},
            {"max_x": -4200.0, "bonus": 80},
        ],
    },
    {
        "name": "1f_bob_to_wf",
        "batch": "1f",
        "src_area": 1,
        "dst_level": 24,
        "dst_area": 1,
        "seed_stars": 26,
        "seed_m64": os.path.join(CHAIN_DIR, "v022.m64"),
        "weights": {"Painting::Enter": 85.0, "StarDoor::Enter": 50.0, "Door::Enter": 45.0},
        "progress_steps": [
            {"min_x": -3000.0, "bonus": 20},
            {"min_x": -500.0, "bonus": 45},
            {"min_x": -100.0, "max_z": -2000.0, "bonus": 80},
        ],
    },
    {
        "name": "1f_wf_to_bbh",
        "batch": "1f",
        "src_area": 1,
        "dst_level": 4,
        "dst_area": 1,
        "seed_stars": 19,
        "seed_m64": os.path.join(CHAIN_DIR, "v016.m64"),
        "global_weights": {
            "Door::Enter": 50.0,
            "StarDoor::Enter": 35.0,
            "Boo::HitFromBehind": 65.0,
            "BbhEntrance::Enter": 110.0,
        },
        "custom_stages": [
            {
                "kind": "Stage",
                "name": "Lobby_To_Courtyard",
                "params": {
                    "level": 6,
                    "area": 1,
                    "grid_log2": 7,
                    "y_grid_log2": 7,
                    "stage_bonus": 40,
                    "directive_weights": {"Door::Enter": 55.0, "StarDoor::Enter": 35.0, "Painting::Enter": 0.0},
                    "progress": {
                        "kind": "thresholds",
                        "steps": [
                            {"min_z": -2200.0, "bonus": 15},
                            {"max_x": -500.0, "max_z": -2000.0, "bonus": 35},
                            {"max_x": -700.0, "max_z": -4200.0, "bonus": 60},
                        ],
                    },
                },
                "children": [],
            },
            {
                "kind": "Stage",
                "name": "Courtyard_To_BBH",
                "params": {
                    "level": 26,
                    "area": 1,
                    "grid_log2": 7,
                    "y_grid_log2": 7,
                    "stage_bonus": 120,
                    "directive_weights": {"Boo::HitFromBehind": 75.0, "BbhEntrance::Enter": 120.0, "Door::Enter": 0.0},
                },
                "children": [
                    {"kind": "BooHitFromBehind", "name": "CourtyardBigBoo", "params": {"max_dist": 1600}}
                ],
            },
            {
                "kind": "Stage",
                "name": "TargetActSelect_1f_wf_to_bbh",
                "params": {"level": 4, "area": 2, "grid_log2": 10, "y_grid_log2": 10, "stage_bonus": 190},
                "children": [],
            },
            {
                "kind": "Stage",
                "name": "Target_1f_wf_to_bbh",
                "params": {"level": 4, "area": 1, "grid_log2": 9, "y_grid_log2": 9, "stage_bonus": 300},
                "children": [],
            },
        ],
        "explore_min": 0.85,
        "speedup_min": 0.50,
    },
    {
        "name": "1f_jrb_to_2f_ttm",
        "batch": "1f",
        "src_area": 1,
        "dst_level": 36,
        "dst_area": 1,
        "seed_stars": 68,
        "seed_m64": os.path.join(CHAIN_DIR, "v066.m64"),
        "global_weights": {
            "KeyDoor::Enter": 90.0,
            "Door::Enter": 45.0,
            "Painting::Enter": 85.0,
        },
        "custom_stages": [
            {
                "kind": "Stage",
                "name": "Lobby_To_Key2",
                "params": {
                    "level": 6,
                    "area": 1,
                    "grid_log2": 7,
                    "y_grid_log2": 7,
                    "stage_bonus": 40,
                    "directive_weights": {"KeyDoor::Enter": 95.0, "Door::Enter": 45.0, "Painting::Enter": 0.0},
                    "progress": {
                        "kind": "thresholds",
                        "steps": [
                            {"max_x": 2000.0, "bonus": 20},
                            {"max_x": 0.0, "min_y": 300.0, "bonus": 45},
                            {"max_x": -500.0, "min_y": 500.0, "max_z": -600.0, "bonus": 70},
                        ],
                    },
                },
                "children": [],
            },
            {
                "kind": "Stage",
                "name": "Upstairs_To_TTM",
                "params": {
                    "level": 6,
                    "area": 2,
                    "grid_log2": 7,
                    "y_grid_log2": 7,
                    "stage_bonus": 120,
                    "directive_weights": {"Painting::Enter": 90.0, "Door::Enter": 25.0, "KeyDoor::Enter": 0.0},
                    "progress": {
                        "kind": "thresholds",
                        "steps": [
                            {"min_z": 1600.0, "bonus": 25},
                            {"min_z": 2800.0, "bonus": 55},
                        ],
                    },
                },
                "children": [],
            },
            {
                "kind": "Stage",
                "name": "TargetActSelect_1f_jrb_to_2f_ttm",
                "params": {"level": 36, "area": 2, "grid_log2": 10, "y_grid_log2": 10, "stage_bonus": 190},
                "children": [],
            },
            {
                "kind": "Stage",
                "name": "Target_1f_jrb_to_2f_ttm",
                "params": {"level": 36, "area": 1, "grid_log2": 9, "y_grid_log2": 9, "stage_bonus": 300},
                "children": [],
            },
        ],
        "explore_min": 0.85,
        "speedup_min": 0.50,
    },
]


def load_existing_edges() -> Dict[str, Dict[str, Any]]:
    if not os.path.exists(EDGES_JSON):
        return {}
    try:
        data = json.load(open(EDGES_JSON))
        items = data.get("edges", data) if isinstance(data, dict) else data
        return {e["edge_name"]: e for e in items if "edge_name" in e}
    except Exception:
        return {}


def save_edges(by_name: Dict[str, Dict[str, Any]]) -> None:
    order = [s["name"] for s in ALL_SPECS]
    ordered = [by_name[n] for n in order if n in by_name]
    for k, v in by_name.items():
        if k not in order:
            ordered.append(v)
    payload = {
        "owner": "scout-3",
        "total_edges": len(ordered),
        "verified_edges": sum(1 for e in ordered if e.get("verified")),
        "edges": ordered,
    }
    with open(EDGES_JSON, "w") as f:
        json.dump(payload, f, indent=2)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch", choices=["2f", "3f_bsmt", "1f", "all"], default="all")
    ap.add_argument("--edges", nargs="*", default=None)
    ap.add_argument("--explore-min", type=float, default=0.60)
    ap.add_argument("--speedup-min", type=float, default=0.40)
    args = ap.parse_args()

    os.makedirs(OUT_ROOT, exist_ok=True)
    if args.edges:
        specs = [s for s in ALL_SPECS if s["name"] in args.edges]
    elif args.batch == "all":
        specs = ALL_SPECS
    else:
        specs = [s for s in ALL_SPECS if s["batch"] == args.batch]

    by_name = load_existing_edges()
    for s in specs:
        print(f"=== Solving {s['name']} (batch={s['batch']}) ===", flush=True)
        res = solve_single_edge(s, args.explore_min, args.speedup_min)
        # Never overwrite an already-verified faster result with a failed or slower run
        prev = by_name.get(s["name"])
        if prev and prev.get("verified"):
            if not res.get("verified") or (res.get("dur_f") or 10**9) > (prev.get("dur_f") or 10**9):
                print(
                    f"[KEEP PREV] {s['name']}: prev={prev.get('dur_f')}f beats new={res.get('dur_f')}f (verified={res.get('verified')})",
                    flush=True,
                )
                continue
        by_name[s["name"]] = res
        save_edges(by_name)
        print(
            f"[DONE] {s['name']}: verified={res.get('verified')} "
            f"exp={res.get('explore_frames_to_course')}f -> best={res.get('best_frames_to_course')}f "
            f"(act_sel={res.get('best_frames_to_act_select')}f, saved={res.get('speedup_saved_f')}f, "
            f"pref={res.get('prefix_match')}, rng={res.get('rng')})",
            flush=True,
        )


if __name__ == "__main__":
    main()
