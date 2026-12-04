#!/usr/bin/env python3
"""Solve & --mode speedup-polish 2F Upstairs hub edges + guided 3f_ttc_to_bits under runs/hub_matrix/gpu-matrix/."""
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools")
from gpu_matrix import ensure_paths
ensure_paths()
from gpu_matrix import solve_hub_edges as she

BASE_DIR = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
CHAIN_DIR = os.path.join(BASE_DIR, "tools/jp_port/chain")
OUT_ROOT = os.path.join(BASE_DIR, "runs/hub_matrix/gpu-matrix")
os.makedirs(OUT_ROOT, exist_ok=True)
she.HUB_MATRIX_DIR = OUT_ROOT

FLOOR2F_SPECS = [
    {
        "name": "2f_thi_to_ttm",
        "src_area": 2,
        "dst_level": 36,
        "dst_area": 1,
        "seed_m64": os.path.join(CHAIN_DIR, "v080.m64"),
        "weights": {"Painting::Enter": 85.0, "Door::Enter": 35.0},
        "progress_steps": [
            {"min_x": -3000.0, "max_y": 2300.0, "bonus": 25},
            {"min_x": -1400.0, "min_z": 2000.0, "bonus": 60},
        ],
    },
    {
        "name": "2f_ttm_to_sl",
        "src_area": 2,
        "dst_level": 10,
        "dst_area": 1,
        "seed_m64": os.path.join(CHAIN_DIR, "v073.m64"),
        "weights": {"Painting::Enter": 85.0, "Door::Enter": 35.0},
        "progress_steps": [
            {"min_x": 500.0, "max_z": 2000.0, "bonus": 25},
            {"min_x": 2200.0, "max_z": 500.0, "bonus": 60},
        ],
    },
    {
        "name": "2f_ttm_to_wdw",
        "src_area": 2,
        "dst_level": 11,
        "dst_area": 1,
        "seed_m64": os.path.join(CHAIN_DIR, "v073.m64"),
        "weights": {"Painting::Enter": 85.0, "Door::Enter": 25.0},
        "progress_steps": [
            {"max_z": 2000.0, "bonus": 25},
            {"max_z": 500.0, "bonus": 60},
        ],
    },
    {
        "name": "2f_wdw_to_sl",
        "src_area": 2,
        "dst_level": 10,
        "dst_area": 1,
        "seed_m64": os.path.join(CHAIN_DIR, "v092.m64"),
        "weights": {"Painting::Enter": 85.0, "Door::Enter": 35.0},
        "progress_steps": [
            {"min_x": 800.0, "bonus": 25},
            {"min_x": 2200.0, "bonus": 60},
        ],
    },
]


def main():
    results = []
    # Run sequentially on 1T (so total across Demo1 + Demo2 + 2F = 3T!)
    for s in FLOOR2F_SPECS:
        r = she.solve_single_edge(s, explore_min=0.55, speedup_min=0.35)
        results.append(r)
        print(f"[2F] {r.get('edge_name', r.get('name'))}: passed={r.get('verify', {}).get('passed', r.get('passed'))} "
              f"exp={r.get('explore_frames_to_course')}f -> best={r.get('best_frames_to_course')}f "
              f"(act_sel={r.get('best_frames_to_act_select')}f, saved={r.get('speedup_saved_f')}f)", flush=True)
    with open(os.path.join(OUT_ROOT, "edges_2f.json"), "w") as f:
        json.dump(results, f, indent=2)
    print(f"Wrote {os.path.join(OUT_ROOT, 'edges_2f.json')}", flush=True)


if __name__ == "__main__":
    main()
