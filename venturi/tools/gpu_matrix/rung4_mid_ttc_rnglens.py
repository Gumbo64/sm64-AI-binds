#!/usr/bin/env python3
"""Rung 4 Live Experiment: Mid-TTC (`TTC_SPEED_RANDOM`) Manip using `#107`'s `RngLens` + `Rng::Toggle` + RTX 4080 Op 8.

Runs an apples-to-apples equal-frame A/B benchmark on `target/release/atlas_search`
(`RAYON_NUM_THREADS=4`, `OSS_SAVE_BUDGET_MB=512`, `baserom.jp.z64`) from a real
`TTC_SPEED_RANDOM` (`gTTCSpeedSetting == 2`) entry seed (`98*`):
  - Arm A (`base`): Standard `Course_TTC` atlas (NO `RngLens`, NO `Rng::Toggle`, NO GPU sidecar)
  - Arm B (`rnglens_gpu`): Identical atlas + 3 mid-TTC `RngLens` choke points (`TTCLowerRng`,
    `TTCMidChokeRng`, `TTCUpperChokeRng`) seeded with live RTX 4080 Op 8 top-90 favorable
    `TTC_SPEED_RANDOM` seeds + `Rng::Toggle` (`OBRRT_TECH=...,rnggrind`, `OBRRT_RNG_TARGETS=...`)
    + live `OSS_GPU_SIDECAR=127.0.0.1:18099`.

Parses `cells.jsonl` & `stats.json` from both arms and reports exact mid-TTC RNG bucket
coverage, Op 8 `hit=1` arrivals, max climb height Y, coins, and FPS!
"""

from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
import time
from typing import Any, Dict, List

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
TOOLS_DIR = os.path.dirname(THIS_DIR)
OBRRT_V2 = os.path.dirname(TOOLS_DIR)
if TOOLS_DIR not in sys.path:
    sys.path.insert(0, TOOLS_DIR)

from gpu_matrix.rng_transplant import gpu_sidecar_op8_screen  # noqa: E402

ATLAS_BIN = os.path.join(OBRRT_V2, "target", "release", "atlas_search")
JP_ROM = "/workspaces/sm64-combined/baserom.jp.z64"
BASE_TTC_ATLAS = os.path.join(OBRRT_V2, "venturi", "atlases", "coin100_ttc.json")
TTC_SEED_M64 = os.path.join(THIS_DIR, "ttc_v101_matrix_seeds", "seeds", "s000_spawn_w9.m64")
OUT_ROOT = os.path.join(THIS_DIR, "rung4_out")


def build_atlases(top90_seeds: List[int]) -> Dict[str, str]:
    os.makedirs(OUT_ROOT, exist_ok=True)
    with open(BASE_TTC_ATLAS) as f:
        base = json.load(f)

    # Adapt to JP 98* -> 100* seed (`stuck_v101_seed.m64` / `s000_spawn_w9.m64`, ttc_speed=2)
    base["version"] = "jp"
    base["name"] = "Rung4TTCMidBase"
    base["config"]["tech_explore"] = "all,-movement,hyperwalk,blj,safeland,-moatwarp,-fastexit,-rnggrind"

    for ch in base["atlas"]["children"]:
        if ch.get("name") == "Course_TTC":
            ch["params"]["min_stars"] = 98
            ch["params"]["max_stars"] = 100
        elif ch.get("name") == "Hub_Exit_TTC":
            ch["params"]["min_stars"] = 100

    base_path = os.path.join(OUT_ROOT, "ttc_base.json")
    with open(base_path, "w") as f:
        json.dump(base, f, indent=2)

    # Treatment arm: add 3 mid-TTC `RngLens` choke points + `Rng::Toggle` directive boost!
    treat = copy.deepcopy(base)
    treat["name"] = "Rung4TTCMidRngLens"
    treat["config"]["tech"] = "all,rnggrind,-moatwarp"
    treat["config"]["tech_explore"] = "all,-movement,hyperwalk,blj,safeland,rnggrind,-moatwarp,-fastexit"
    treat["config"]["directive_weights"]["Rng::Toggle"] = 10.0

    for ch in treat["atlas"]["children"]:
        if ch.get("name") == "Course_TTC":
            ch["params"]["directive_rules"].append({"weights": {"Rng::Toggle": 10.0}})
            ch["children"].extend([
                {
                    "kind": "RngLens",
                    "name": "TTCLowerRng",
                    "params": {
                        "level": 14,
                        "area": 1,
                        "min": [-2500, -4900, -2500],
                        "max": [2500, -2500, 2500],
                        "grid_log2": 0,
                        "rng_buckets": 16,
                        "target_seeds": top90_seeds,
                        "gt_mod": 0,
                    },
                },
                {
                    "kind": "RngLens",
                    "name": "TTCMidChokeRng",
                    "params": {
                        "level": 14,
                        "area": 1,
                        "min": [-2500, -2500, -2500],
                        "max": [2500, 1200, 2500],
                        "grid_log2": 0,
                        "rng_buckets": 24,
                        "target_seeds": top90_seeds,
                        "gt_mod": 0,
                    },
                },
                {
                    "kind": "RngLens",
                    "name": "TTCUpperChokeRng",
                    "params": {
                        "level": 14,
                        "area": 1,
                        "min": [-2500, 1200, -2500],
                        "max": [2500, 5200, 2500],
                        "grid_log2": 0,
                        "rng_buckets": 16,
                        "target_seeds": top90_seeds,
                        "gt_mod": 0,
                    },
                },
            ])

    treat_path = os.path.join(OUT_ROOT, "ttc_rnglens.json")
    with open(treat_path, "w") as f:
        json.dump(treat, f, indent=2)

    return {"base": base_path, "rnglens": treat_path}


def parse_run_dir(name: str, out_dir: str, wall_s: float, frames_budget: int) -> Dict[str, Any]:
    stats_path = os.path.join(out_dir, "stats.json")
    objs_path = os.path.join(out_dir, "objectives.json")
    cells_path = os.path.join(out_dir, "cells.jsonl")
    stats = json.load(open(stats_path)) if os.path.exists(stats_path) else {}
    objs_raw = json.load(open(objs_path)) if os.path.exists(objs_path) else []

    # Map obj_id -> (name, kind, field_names)
    obj_info: Dict[int, Dict[str, Any]] = {}
    if isinstance(objs_raw, list):
        for idx, o in enumerate(objs_raw):
            oid = int(o.get("id", idx))
            obj_info[oid] = o
    elif isinstance(objs_raw, dict):
        for o in objs_raw.get("objectives", []):
            obj_info[int(o["id"])] = o

    ttc_stage_ids = {oid for oid, o in obj_info.items() if o.get("name") == "Course_TTC"}
    rnglens_ids = {o.get("name"): oid for oid, o in obj_info.items() if o.get("kind") == "RngLens"}

    total_cells = 0
    ttc_cells = 0
    max_coins_bucket = 0
    max_red_coins = 0
    max_y_progress = 0
    lens_buckets: Dict[str, set] = {n: set() for n in rnglens_ids}
    lens_hits: Dict[str, int] = {n: 0 for n in rnglens_ids}

    if os.path.exists(cells_path):
        with open(cells_path) as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                rec = json.loads(line)
                total_cells += 1
                key = rec.get("key") or []
                obj_fields: Dict[int, Dict[str, int]] = {}
                for triple in key:
                    if not isinstance(triple, list) or len(triple) < 3:
                        continue
                    oid, fidx, val = int(triple[0]), int(triple[1]), int(triple[2])
                    fnames = obj_info.get(oid, {}).get("fields") or []
                    fname = fnames[fidx] if 0 <= fidx < len(fnames) else f"f{fidx}"
                    obj_fields.setdefault(oid, {})[fname] = val

                for tid in ttc_stage_ids:
                    if tid in obj_fields:
                        ttc_cells += 1
                        fd = obj_fields[tid]
                        max_coins_bucket = max(max_coins_bucket, int(fd.get("coins", 0)))
                        max_red_coins = max(max_red_coins, int(fd.get("red_coins", 0)))
                        max_y_progress = max(max_y_progress, int(fd.get("progress", 0)))

                for lname, lid in rnglens_ids.items():
                    if lid in obj_fields:
                        fd = obj_fields[lid]
                        if "rng" in fd:
                            lens_buckets[lname].add(fd["rng"])
                        if fd.get("hit", 0) == 1:
                            lens_hits[lname] += 1

    ga = stats.get("ga", {})
    ga_kinds = ga.get("kinds", {})
    rng_toggle_stats = ga_kinds.get("Rng::Toggle", {})
    elapsed = float(stats.get("elapsed_s", wall_s or 1.0))
    frames_emu = int(stats.get("frames", frames_budget))

    return {
        "arm": name,
        "wall_s": round(elapsed, 2),
        "frames": frames_emu,
        "fps": round(frames_emu / max(elapsed, 1e-6), 1),
        "total_cells": total_cells,
        "ttc_cells": ttc_cells,
        "ga_added": ga.get("added", 0),
        "ga_improved": ga.get("improved", 0),
        "ga_met": ga.get("met", 0),
        "ga_succ": ga.get("succ", 0),
        "rng_toggle_stats": rng_toggle_stats,
        "max_coins_bucket": max_coins_bucket,
        "max_red_coins": max_red_coins,
        "max_y_progress": max_y_progress,
        "rnglens_distinct_rng_buckets": {k: len(v) for k, v in lens_buckets.items()},
        "rnglens_op8_target_hits": lens_hits,
        "rss_mb": round(stats.get("rss_bytes", 0) / (1024 * 1024), 1),
    }


def run_arm(name: str, atlas_path: str, out_dir: str, frames_budget: int, extra_env: Dict[str, str], reuse: bool = False) -> Dict[str, Any]:
    if reuse and os.path.exists(os.path.join(out_dir, "stats.json")):
        return parse_run_dir(name, out_dir, 0.0, frames_budget)
    os.makedirs(out_dir, exist_ok=True)
    env = os.environ.copy()
    env.update({
        "RAYON_NUM_THREADS": "4",
        "OSS_SAVE_BUDGET_MB": "512",
    })
    env.update(extra_env)

    cmd = [
        ATLAS_BIN,
        "--atlas", atlas_path,
        "--rom", JP_ROM,
        "--seed", TTC_SEED_M64,
        "--frames", str(frames_budget),
        "--out", out_dir,
    ]
    t0 = time.perf_counter()
    proc = subprocess.run(cmd, env=env, capture_output=True, text=True)
    wall_s = time.perf_counter() - t0
    if proc.returncode != 0:
        raise RuntimeError(f"Arm {name} failed (rc={proc.returncode}):\n{proc.stderr[-1500:]}\n{proc.stdout[-1500:]}")
    return parse_run_dir(name, out_dir, wall_s, frames_budget)


def main() -> None:
    print("=== Rung 4: Live Mid-TTC (`TTC_SPEED_RANDOM`) `RngLens` + `Rng::Toggle` + RTX 4080 Op 8 A/B ===")
    gpu_res, rtt = gpu_sidecar_op8_screen("127.0.0.1:18099", course_id=14, horizon=220, seeds=[], top_k=90)
    assert gpu_res and len(gpu_res) == 90, "RTX 4080 sidecar :18099 Op 8 must be live!"
    top90 = list(gpu_res.keys())
    targets_env = ",".join(f"0x{s:04x}" for s in top90)
    print(f"  RTX 4080 Op 8 screened all 65,536 TTC seeds in {rtt:.2f} ms -> top 90 target_seeds (first 5: {[hex(s) for s in top90[:5]]})")

    atlases = build_atlases(top90)
    frames = 3_000_000

    res_base = run_arm(
        name="base_no_rnglens",
        atlas_path=atlases["base"],
        out_dir=os.path.join(OUT_ROOT, "run_base"),
        frames_budget=frames,
        extra_env={},
        reuse=True,
    )
    print(
        f"  [Arm A: BASE]    wall={res_base['wall_s']}s fps={res_base['fps']:.0f} ttc_cells={res_base['ttc_cells']} "
        f"ga_met={res_base['ga_met']} coins_b={res_base['max_coins_bucket']} reds={res_base['max_red_coins']} prog_y={res_base['max_y_progress']} rss={res_base['rss_mb']}MB"
    )

    res_treat = run_arm(
        name="rnglens_rngtoggle_gpu",
        atlas_path=atlases["rnglens"],
        out_dir=os.path.join(OUT_ROOT, "run_rnglens"),
        frames_budget=frames,
        extra_env={
            "OBRRT_RNG_TARGETS": targets_env,
            "OSS_GPU_SIDECAR": "127.0.0.1:18099",
        },
        reuse=False,
    )
    print(
        f"  [Arm B: RNGLENS] wall={res_treat['wall_s']}s fps={res_treat['fps']:.0f} ttc_cells={res_treat['ttc_cells']} "
        f"ga_met={res_treat['ga_met']} coins_b={res_treat['max_coins_bucket']} reds={res_treat['max_red_coins']} prog_y={res_treat['max_y_progress']} rss={res_treat['rss_mb']}MB\n"
        f"                   RngLens distinct RNG buckets={res_treat['rnglens_distinct_rng_buckets']} Op8 target hits={res_treat['rnglens_op8_target_hits']}\n"
        f"                   Rng::Toggle GA stats={res_treat['rng_toggle_stats']}"
    )

    out_json = os.path.join(OUT_ROOT, "rung4_ab_results.json")
    with open(out_json, "w") as f:
        json.dump({"gpu_op8_rtt_ms": round(rtt, 2), "top90_sample": top90[:10], "base": res_base, "rnglens": res_treat}, f, indent=2)
    print(f"  Saved Rung 4 A/B results -> {out_json}")


if __name__ == "__main__":
    main()
