#!/usr/bin/env python3
"""Solve & --mode speedup-polish Tier-1 same-floor hub edges under runs/hub_matrix/<edge_name>/."""
from __future__ import annotations

import argparse
import json
import os
import struct
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Dict, List, Optional

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools")
from gpu_matrix import ensure_paths
ensure_paths()
import jp_core

BASE_DIR = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
ATLAS_BIN = os.path.join(BASE_DIR, "target/release/atlas_search")
JP_ROM = "/workspaces/sm64-combined/baserom.jp.z64"
HUB_MATRIX_DIR = os.path.join(BASE_DIR, "runs/hub_matrix")
CHAIN_DIR = os.path.join(BASE_DIR, "tools/jp_port/chain")


def make_hub_edge_atlas(
    edge_name: str,
    src_area: int,
    dst_level: int,
    dst_area: int,
    directive_weights: Dict[str, float],
    progress_steps: Optional[List[Dict[str, Any]]] = None,
    extra_children: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Build a minimal focused single-edge hub atlas for fast 1T exploration & speedup."""
    hub_params: Dict[str, Any] = {
        "level": 6,
        "area": src_area,
        "grid_log2": 7,
        "y_grid_log2": 7,
        "stage_bonus": 10,
        "directive_weights": directive_weights,
    }
    if progress_steps:
        hub_params["progress"] = {"kind": "thresholds", "steps": progress_steps}

    hub_stage = {
        "kind": "Stage",
        "name": f"Hub_{edge_name}",
        "params": hub_params,
        "children": extra_children or [],
    }
    dst_stage = {
        "kind": "Stage",
        "name": f"Target_{edge_name}",
        "params": {
            "level": dst_level,
            "area": dst_area,
            "grid_log2": 9,
            "y_grid_log2": 9,
            "stage_bonus": 200,
        },
        "children": [],
    }
    # Also include act-select area=2 if main course so entering painting immediately scores bonus!
    stages = [hub_stage, dst_stage]
    if dst_level in (5, 7, 8, 9, 10, 11, 12, 13, 14, 15, 22, 23, 24, 36):
        stages.append({
            "kind": "Stage",
            "name": f"TargetActSelect_{edge_name}",
            "params": {
                "level": dst_level,
                "area": 2,
                "grid_log2": 10,
                "y_grid_log2": 10,
                "stage_bonus": 120,
            },
            "children": [],
        })

    return {
        "name": f"hub_edge_{edge_name}",
        "version": "jp",
        "config": {
            "tech": "all",
            "tech_explore": "all,-movement,hyperwalk,blj,safeland,fastexit,bljany",
            "exclude_directives": ["Sign::Read", "OneUp::Collect", "OneUpTrigger::Touch", "Mario::Wait"],
            "directive_weights": {
                "Star::Collect": 0.0,
                "Npc::Talk": 0.0,
                "Mips::Catch": 0.0,
                "Painting::Enter": 0.0,
                "TtcClock::EnterAt": 0.0,
                "SecretEntrance::Enter": 0.0,
                "BowserStage::Enter": 0.0,
                "StarDoor::Enter": 0.0,
                "Door::Enter": 0.0,
                "WarpHole::Enter": 0.0,
                **directive_weights,
            },
        },
        "atlas": {
            "kind": "Root",
            "name": f"Root_{edge_name}",
            "params": {"grid_log2": 10},
            "children": stages,
        },
    }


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


def verify_edge_frame0(
    m64_path: str,
    seed_m64: str,
    target_level: int,
    target_area: int = 1,
) -> Dict[str, Any]:
    """Continuous Frame-0 JP WASM verification + exact edge timing & exit telemetry."""
    _hs, seed_pads = jp_core.load_m64(seed_m64)
    hdr, pads = jp_core.load_m64(m64_path)
    n_seed = len(seed_pads)
    prefix_match = sum(
        1 for i in range(min(n_seed, len(pads)))
        if (pads[i].button, pads[i].stick_x, pads[i].stick_y)
        == (seed_pads[i].button, seed_pads[i].stick_x, seed_pads[i].stick_y)
    )
    gen = jp_core.SM64GameGenerator.from_file(JP_ROM)
    g = gen.create_game()
    sj = jp_core.FastState(g, jp_core.JP)

    first_act_sel_f = None
    first_dst_f = None
    dst_state = None
    for i, p in enumerate(pads):
        g.step_game(p)
        if i >= n_seed + 1:
            if first_act_sel_f is None and sj.level == target_level and sj.area == 2:
                first_act_sel_f = i
            if first_dst_f is None and sj.level == target_level and sj.area == target_area:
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

    # Check header CRC / country
    raw = open(m64_path, "rb").read(0x100)
    crc = struct.unpack_from("<I", raw, 0xE4)[0]
    cc = struct.unpack_from("<H", raw, 0xE8)[0]

    return {
        "passed": first_dst_f is not None,
        "seed_frames": n_seed,
        "total_frames": len(pads),
        "prefix_match": f"{prefix_match}/{n_seed}",
        "crc": f"0x{crc:08x}",
        "country": f"0x{cc:04x}",
        "dst_state": dst_state,
    }


def solve_single_edge(spec: Dict[str, Any], explore_min: float = 0.65, speedup_min: float = 0.50) -> Dict[str, Any]:
    name = spec["name"]
    out_dir = os.path.join(HUB_MATRIX_DIR, name)
    os.makedirs(out_dir, exist_ok=True)
    atlas_path = os.path.join(out_dir, "atlas.json")
    explore_dir = os.path.join(out_dir, "explore_run")
    explore_m64 = os.path.join(out_dir, "explore.m64")
    speed_dir = os.path.join(out_dir, "speedup_run")
    best_m64 = os.path.join(out_dir, "best.m64")

    atlas = make_hub_edge_atlas(
        edge_name=name,
        src_area=spec["src_area"],
        dst_level=spec["dst_level"],
        dst_area=spec.get("dst_area", 1),
        directive_weights=spec["weights"],
        progress_steps=spec.get("progress_steps"),
        extra_children=spec.get("extra_children"),
    )
    with open(atlas_path, "w") as f:
        json.dump(atlas, f, indent=2)

    _hs, seed_pads = jp_core.load_m64(spec["seed_m64"])
    n_seed = len(seed_pads)
    dst_lv = spec["dst_level"]
    dst_ar = spec.get("dst_area", 1)

    env = os.environ.copy()
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_SAVE_BUDGET_MB"] = "256"
    env["OSS_TRIAL_GOAL"] = f"zone:{dst_lv}.{dst_ar}"
    env["OSS_TRIAL_FROM"] = str(n_seed)
    env["OBRRT_PAINTING_FAST"] = "1"
    if spec.get("extra_env"):
        env.update(spec["extra_env"])

    t0 = time.time()
    cmd_exp = [
        "nice", "-n", "10", ATLAS_BIN,
        atlas_path, str(explore_min), "42",
        "--mode", "explore",
        "--rom", JP_ROM,
        "--seed", spec["seed_m64"],
        "--out", explore_dir,
        "--export-m64", explore_m64,
    ]
    p1 = subprocess.run(cmd_exp, env=env, capture_output=True, text=True)
    exp_sec = round(time.time() - t0, 1)

    if not os.path.exists(explore_m64):
        return {"name": name, "passed": False, "error": "no explore.m64", "stderr": p1.stderr[-400:]}
    fix_jp_m64_header(explore_m64)
    v_exp = verify_edge_frame0(explore_m64, spec["seed_m64"], dst_lv, dst_ar)
    if not v_exp["passed"]:
        return {"name": name, "passed": False, "explore_sec": exp_sec, "verify_exp": v_exp, "stdout_tail": p1.stdout[-400:]}

    # Phase 2: --mode speedup polish from n_seed to hit frame!
    hit_f = v_exp["dst_state"]["frame"]
    env_sp = env.copy()
    env_sp["OSS_SPEED_FROM"] = str(max(0, n_seed - 2))
    env_sp["OSS_SPEED_TO"] = str(hit_f + 5)
    env_sp["OSS_CORRIDOR"] = "0"
    env_sp["OSS_SPEED_EXPLORE"] = "0.35"

    t1 = time.time()
    cmd_sp = [
        "nice", "-n", "10", ATLAS_BIN,
        atlas_path, str(speedup_min), "101",
        "--mode", "speedup",
        "--rom", JP_ROM,
        "--load-m64", explore_m64,
        "--out", speed_dir,
        "--export-m64", best_m64,
    ]
    p2 = subprocess.run(cmd_sp, env=env_sp, capture_output=True, text=True)
    sp_sec = round(time.time() - t1, 1)

    chosen_m64 = explore_m64
    v_best = v_exp
    if os.path.exists(best_m64):
        fix_jp_m64_header(best_m64)
        v_sp = verify_edge_frame0(best_m64, spec["seed_m64"], dst_lv, dst_ar)
        if v_sp["passed"] and v_sp["dst_state"]["frame"] <= v_exp["dst_state"]["frame"]:
            chosen_m64 = best_m64
            v_best = v_sp
        else:
            # Copy explore_m64 to best.m64 if explore was faster
            open(best_m64, "wb").write(open(explore_m64, "rb").read())
            chosen_m64 = best_m64
    else:
        open(best_m64, "wb").write(open(explore_m64, "rb").read())
        chosen_m64 = best_m64

    meta = {
        "edge_name": name,
        "from_checkpoint_m64": spec["seed_m64"],
        "target_zone": f"{dst_lv}.{dst_ar}",
        "best_m64": best_m64,
        "explore_frames_to_course": v_exp["dst_state"]["edge_frames_to_course"],
        "best_frames_to_course": v_best["dst_state"]["edge_frames_to_course"],
        "best_frames_to_act_select": v_best["dst_state"]["edge_frames_to_act_select"],
        "speedup_saved_f": v_exp["dst_state"]["edge_frames_to_course"] - v_best["dst_state"]["edge_frames_to_course"],
        "explore_sec": exp_sec,
        "speedup_sec": sp_sec,
        "verify": v_best,
    }
    with open(os.path.join(out_dir, "meta.json"), "w") as f:
        json.dump(meta, f, indent=2)
    return meta


TIER1_SPECS = [
    {
        "name": "3f_rr_to_wmotr",
        "src_area": 2,
        "dst_level": 31,
        "dst_area": 1,
        "seed_m64": os.path.join(CHAIN_DIR, "v099.m64"),
        "weights": {"SecretEntrance::Enter": 70.0, "WarpHole::Enter": 50.0, "Painting::Enter": 0.0},
        "progress_steps": [
            {"min_x": -1000.0, "min_y": 2100.0, "bonus": 20},
            {"min_x": 1000.0, "min_y": 2100.0, "bonus": 45},
            {"min_x": 2200.0, "min_y": 2500.0, "bonus": 80},
        ],
    },
    {
        "name": "3f_ttc_to_bits",
        "src_area": 2,
        "dst_level": 21,
        "dst_area": 1,
        "seed_m64": os.path.join(CHAIN_DIR, "v100.m64"),
        "weights": {"BowserStage::Enter": 75.0, "StarDoor::Enter": 50.0, "Tech::EndlessStairsBlj": 45.0, "Door::Enter": 25.0},
        "progress_steps": [
            {"max_z": 6000.0, "min_y": 2100.0, "bonus": 25},
            {"min_y": 3050.0, "max_z": 1000.0, "bonus": 55},
            {"min_y": 4600.0, "max_z": -2200.0, "bonus": 95},
        ],
    },
    {
        "name": "3f_ttc_to_rr",
        "src_area": 2,
        "dst_level": 15,
        "dst_area": 1,
        "seed_m64": os.path.join(CHAIN_DIR, "v100.m64"),
        "weights": {"Painting::Enter": 75.0, "WarpHole::Enter": 30.0},
        "progress_steps": [
            {"max_x": -1200.0, "min_y": 2100.0, "bonus": 25},
            {"max_x": -2400.0, "min_y": 2500.0, "bonus": 60},
        ],
    },
    {
        "name": "basement_ssl_to_lll",
        "src_area": 3,
        "dst_level": 22,
        "dst_area": 1,
        "seed_m64": os.path.join(CHAIN_DIR, "v059.m64"),
        "weights": {"Painting::Enter": 80.0, "Door::Enter": 20.0},
        "progress_steps": [
            {"min_x": -2200.0, "max_z": -2000.0, "bonus": 30},
            {"min_x": -1800.0, "max_z": -3200.0, "bonus": 60},
        ],
    },
]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--edges", nargs="*", default=None)
    ap.add_argument("--explore-min", type=float, default=0.65)
    ap.add_argument("--speedup-min", type=float, default=0.50)
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()

    specs = TIER1_SPECS if not args.edges else [s for s in TIER1_SPECS if s["name"] in args.edges]
    results = []
    with ThreadPoolExecutor(max_workers=min(args.workers, len(specs))) as ex:
        futs = {ex.submit(solve_single_edge, s, args.explore_min, args.speedup_min): s["name"] for s in specs}
        for fut in as_completed(futs):
            r = fut.result()
            results.append(r)
            print(f"[EDGE] {r.get('edge_name', r.get('name'))}: passed={r.get('verify', {}).get('passed', r.get('passed'))} "
                  f"exp={r.get('explore_frames_to_course')}f -> best={r.get('best_frames_to_course')}f "
                  f"(act_sel={r.get('best_frames_to_act_select')}f, saved={r.get('speedup_saved_f')}f)")
    out_summary = os.path.join(HUB_MATRIX_DIR, "tier1_summary.json")
    with open(out_summary, "w") as f:
        json.dump(results, f, indent=2)
    print(f"Wrote {out_summary}")


if __name__ == "__main__":
    main()
